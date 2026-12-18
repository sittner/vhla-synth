-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- fcpu_chan: the command channel between the main CPU and the flash CPU (docs/system.md 7.4.2 "The command channel";
-- fw/flash/hw.h R_CH_*): the mailbox and the 256-byte page buffer, both CPUs' sides.
--
-- The main CPU's side (FC10-FC1F; d550_bus's convention for the boot devices: `mc_a` = A - FC10H, `mc_wr` / `mc_rd`
-- one clock each behind the bus cycle, `mc_rdata` a function of `mc_a` and the registers, taken by d550_bus before
-- the read strobe):
--   FC10 W  CMD: a command code; the write sets BUSY. A write while BUSY is not taken and sets OVERRUN. R: the code
--   FC11 R  STATUS: bit 7 busy, 6 error, 5 overrun (cleared by the next command taken), 4 failure state, 3 power-fail
--           seen, 1 loader requested (cleared by the first read that returned it), 0 loaded; bit 2 0
--   FC12 R  RESULT          FC13-FC17 R/W  ARG0-ARG4          FC18 R/W  BUFPTR (0-255)
--   FC19 R/W  BUFDATA: the page buffer's byte at BUFPTR; a read or a write moves BUFPTR on by one
--   FC1A R  PROGRESS        FC1B-FC1F read FFH; writes to read-only registers are dropped
-- The flash CPU's side (fcpu_io's request, one at a time; `f_a` = the offset from FFFF F800H, bits 10-2):
--   040 R  CMD   044 R  STATUS (as the main CPU reads it, nothing cleared); W bits 6, 4, 3, 0 as written, bit 1 set by
--   a 1   048 R/W RESULT   04C R  ARG0-ARG3 in bits 7-0 ... 31-24   050 R  ARG4   054 R/W PROGRESS
--   058 W  DONE: BUSY 0   700-7FC  the page buffer, words with byte enables
-- "Loader requested" is cleared by the read that returned it: the read strobe comes behind the byte the main CPU
-- took (up to a state of the CPU later), so a bit set in between would be cleared unseen. The bit therefore becomes
-- clearable only after it has stood AGE clocks (more than the longest distance from the byte's sample to the strobe:
-- 2 states of 16 clocks at the core's 6 MHz states); a read strobe before that leaves it set.
-- The page buffer is four byte lanes of 64 x 8 (distributed RAM: one write port and two asynchronous read ports
-- each). The protocol keeps the two sides apart (7.4.2: the main CPU fills and reads the buffer while BUSY = 0, the
-- flash CPU uses it while BUSY = 1); for a clock in which both access it anyway (the text is silent: a decision
-- of this block [O]) the main CPU's write has the write port, the flash CPU's access waits one clock
-- (`f_wait`), and both writes land. A read sees a write of either side from the clock after it.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity fcpu_chan is
  generic (AGE : natural := 63; FAULT : natural := 0);  -- FAULT 1: the loader bit cleared by any read strobe;
                                                         -- 2: a CMD written while BUSY is taken;
                                                         -- 3: the buffer's write a clock late
  port (
    clk, rst  : in  std_logic;
    -- the main CPU
    mc_a      : in  unsigned(3 downto 0);
    mc_wr     : in  std_logic;
    mc_rd     : in  std_logic;
    mc_wdata  : in  std_logic_vector(7 downto 0);
    mc_rdata  : out std_logic_vector(7 downto 0);
    -- the flash CPU
    f_req     : in  std_logic;                         -- one clock (or held while f_wait)
    f_we      : in  std_logic;
    f_be      : in  std_logic_vector(3 downto 0);
    f_a       : in  unsigned(10 downto 2);
    f_wdata   : in  std_logic_vector(31 downto 0);
    f_wait    : out std_logic;                         -- the request is not taken in this clock
    f_rdata   : out std_logic_vector(31 downto 0);     -- the register / buffer word at f_a (combinational)
    failure   : out std_logic
  );
end entity;

architecture rtl of fcpu_chan is
  type lane_t is array (0 to 63) of std_logic_vector(7 downto 0);
  type byte4_t is array (0 to 3) of std_logic_vector(7 downto 0);
  signal rd_m, rd_f : byte4_t;                          -- each lane's byte at BUFPTR / at f_a
  type args_t is array (0 to 4) of std_logic_vector(7 downto 0);
  signal arg : args_t := (others => x"00");
  signal cmd, result, progress : std_logic_vector(7 downto 0) := x"00";
  signal ptr : unsigned(7 downto 0) := (others => '0');
  signal busy, ovr, loader : std_logic := '0';
  signal bits : std_logic_vector(3 downto 0) := "0000";  -- STATUS bits 6, 4, 3, 0
  signal ld_age : natural range 0 to AGE := 0;
  signal status : std_logic_vector(7 downto 0);
  signal mbuf_we : std_logic;
  signal wa : unsigned(5 downto 0);
  signal is_buf : std_logic;
  signal fwr_buf : std_logic;
  signal rd_main : std_logic_vector(7 downto 0);
begin
  status  <= busy & bits(3) & ovr & bits(2) & bits(1) & '0' & loader & bits(0);
  mbuf_we <= '1' when mc_wr = '1' and mc_a = 9 else '0';
  is_buf  <= '1' when f_a(10 downto 8) = "111" else '0';
  f_wait  <= mbuf_we and f_req and is_buf;
  fwr_buf <= f_req and f_we and is_buf and not mbuf_we;
  wa      <= ptr(7 downto 2) when mbuf_we = '1' else f_a(7 downto 2);

  -- the page buffer: four lanes of 64 x 8, each a RAM of its own with ONE clocked write port (address wa, the two
  -- sides' writes multiplexed in front of it: the main CPU's first, `f_wait` holds the flash CPU's for a clock) and two
  -- asynchronous read ports (BUFPTR for the main CPU, f_a for the flash CPU): the form of the part's LUT RAM
  -- (RAM64X1D / RAM64M), inferred. The initial value 0 is a RAM's INIT, not registers.
  g_lane : for l in 0 to 3 generate
    signal mem : lane_t := (others => x"00");
    signal we  : std_logic;
    signal wd  : std_logic_vector(7 downto 0);
    signal we1 : std_logic := '0';                      -- (FAULT 3 only: the write a clock late)
    signal wd1 : std_logic_vector(7 downto 0);
    signal wa1 : unsigned(5 downto 0);
  begin
    we <= '1' when (mbuf_we = '1' and to_integer(ptr(1 downto 0)) = l) or (fwr_buf = '1' and f_be(l) = '1') else '0';
    wd <= mc_wdata when mbuf_we = '1' else f_wdata(8 * l + 7 downto 8 * l);
    process (clk)
    begin
      if rising_edge(clk) then
        if FAULT = 3 then
          we1 <= we; wd1 <= wd; wa1 <= wa;
          if we1 = '1' then mem(to_integer(wa1)) <= wd1; end if;
        elsif we = '1' then mem(to_integer(wa)) <= wd; end if;
      end if;
    end process;
    rd_m(l) <= mem(to_integer(ptr(7 downto 2)));
    rd_f(l) <= mem(to_integer(f_a(7 downto 2)));
  end generate;

  process (clk)
    variable o : natural;
  begin
    if rising_edge(clk) then
      -- the main CPU
      if mc_wr = '1' then
        case to_integer(mc_a) is
          when 0 =>
            if busy = '1' and FAULT /= 2 then ovr <= '1';
            else busy <= '1'; ovr <= '0'; cmd <= mc_wdata; end if;
          when 3 to 7 => arg(to_integer(mc_a) - 3) <= mc_wdata;
          when 8 => ptr <= unsigned(mc_wdata);
          when 9 => ptr <= ptr + 1;
          when others => null;
        end case;
      end if;
      if mc_rd = '1' then
        if mc_a = 1 and (ld_age = AGE or FAULT = 1) then loader <= '0'; end if;
        if mc_a = 9 then ptr <= ptr + 1; end if;
      end if;
      if loader = '0' then ld_age <= 0; elsif ld_age /= AGE then ld_age <= ld_age + 1; end if;
      -- the flash CPU
      if f_req = '1' and f_we = '1' and is_buf = '0' then
        o := to_integer(f_a(7 downto 2));
        case o is
          when 16#44# / 4 =>
            bits <= f_wdata(6) & f_wdata(4) & f_wdata(3) & f_wdata(0);
            if f_wdata(1) = '1' then loader <= '1'; end if;
          when 16#48# / 4 => result <= f_wdata(7 downto 0);
          when 16#54# / 4 => progress <= f_wdata(7 downto 0);
          when 16#58# / 4 => busy <= '0';
          when others => null;
        end case;
      end if;
      if rst = '1' then
        busy <= '0'; ovr <= '0'; loader <= '0'; bits <= "0000"; cmd <= x"00"; result <= x"00"; progress <= x"00";
        ptr <= (others => '0'); arg <= (others => x"00"); ld_age <= 0;
      end if;
    end if;
  end process;

  with to_integer(mc_a) select rd_main <=
    cmd                              when 0,
    status                           when 1,
    result                           when 2,
    arg(0)                           when 3,
    arg(1)                           when 4,
    arg(2)                           when 5,
    arg(3)                           when 6,
    arg(4)                           when 7,
    std_logic_vector(ptr)            when 8,
    rd_m(to_integer(ptr(1 downto 0))) when 9,
    progress                         when 10,
    x"FF"                            when others;
  mc_rdata <= rd_main;

  process (all)
    variable o : natural;
  begin
    f_rdata <= (others => '0');
    if is_buf = '1' then
      f_rdata <= rd_f(3) & rd_f(2) & rd_f(1) & rd_f(0);
    else
      o := to_integer(f_a(7 downto 2));
      case o is
        when 16#40# / 4 => f_rdata(7 downto 0) <= cmd;
        when 16#44# / 4 => f_rdata(7 downto 0) <= status;
        when 16#48# / 4 => f_rdata(7 downto 0) <= result;
        when 16#4C# / 4 => f_rdata <= arg(3) & arg(2) & arg(1) & arg(0);
        when 16#50# / 4 => f_rdata(7 downto 0) <= arg(4);
        when 16#54# / 4 => f_rdata(7 downto 0) <= progress;
        when others => null;
      end case;
    end if;
  end process;
  failure <= bits(2);
end architecture;
