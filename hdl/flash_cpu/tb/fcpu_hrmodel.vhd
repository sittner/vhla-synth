-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- fcpu_hrmodel: a stand-in for the HyperRAM behind the flash CPU's client port (hdl/flash_cpu/README.md 6.1),
-- for the program bench: the memory (8 MiB) with the controller's timing as measured on its arbiter
-- (hdl/hyperram/README.md) on an idle bus: the controller takes a request when it is free (in the clock
-- behind `nv_req` on an idle bus: `nv_ack`); a read's first word comes 19 clocks after it was taken (20 behind the
-- request), a two-word read is two single reads (the HyperRAM block's bench: the second word 35 clocks behind the
-- request), the controller busy 15 clocks a single read; a write is done when taken and keeps the controller 15
-- clocks (one transaction, one or two words: measured on an idle bus). With PCM the LA32's worst case comes first: two single reads (30 clocks)
-- every 96 clocks. Not the arbiter (part B's, with its device model in hdl/hyperram); the bench's figures are the
-- program's work, the arbiter's are measured there.
-- The main CPU's stores come in through `m_we` (a byte at `m_a`), at once (the CPU's port has priority over the flash
-- CPU's in the arbiter). `pwr` (rising) fills the memory with the power-on pattern 5A A5 3C C3 (the device's content
-- at power-on is undefined; fw/flash/host/hwsim.c uses the same) and starts `ready` T_READY clocks later. `dump`
-- (rising) writes the whole memory to DUMPF.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity fcpu_hrmodel is
  generic (PCM : boolean := false; T_READY : natural := 1000; DUMPF : string := "hr.bin");
  port (
    clk      : in  std_logic;
    pwr      : in  std_logic;
    ready    : out std_logic;
    nv_req   : in  std_logic;
    nv_we    : in  std_logic;
    nv_n2    : in  std_logic;
    nv_addr  : in  unsigned(21 downto 0);
    nv_wdata : in  std_logic_vector(31 downto 0);
    nv_be    : in  std_logic_vector(3 downto 0);
    nv_ack   : out std_logic;
    nv_valid : out std_logic;
    nv_rdata : out std_logic_vector(15 downto 0);
    m_we     : in  std_logic := '0';
    m_a      : in  unsigned(22 downto 0) := (others => '0');
    m_d      : in  std_logic_vector(7 downto 0) := x"00";
    dump     : in  std_logic := '0';
    reads, writes : out natural
  );
end entity;

architecture sim of fcpu_hrmodel is
  type mem_t is array (natural range <>) of natural range 0 to 255;
  type mem_p is access mem_t;
begin
  process (clk, dump)
    variable mem : mem_p := new mem_t'(0 to 16#7FFFFF# => 0);
    variable ctl : natural := 0;                        -- clocks until the controller is free
    variable pend : boolean := false;
    variable p_we, p_n2 : std_logic;
    variable p_a : natural;
    variable p_d : std_logic_vector(31 downto 0);
    variable p_be : std_logic_vector(3 downto 0);
    variable r_left : natural := 0;                     -- clocks until a read's first word
    variable r_n2 : std_logic := '0';
    variable r_a : natural := 0;
    variable w2 : boolean := false;                     -- the second word is the one under way
    variable pcm_t : natural := 0;
    variable pcm_due : boolean := false;
    variable rdy_t : natural := 0;
    variable powered : boolean := false;
    variable nr, nw : natural := 0;
    type char_file is file of character;
    file df : char_file;

    impure function word(a : natural) return std_logic_vector is
    begin
      return std_logic_vector(to_unsigned(mem(2 * a + 1), 8)) & std_logic_vector(to_unsigned(mem(2 * a), 8));
    end function;
    procedure put(a : natural; d : std_logic_vector(15 downto 0); be : std_logic_vector(1 downto 0)) is
    begin
      if be(0) = '1' then mem(2 * a) := to_integer(unsigned(d(7 downto 0))); end if;
      if be(1) = '1' then mem(2 * a + 1) := to_integer(unsigned(d(15 downto 8))); end if;
    end procedure;
  begin
    if rising_edge(clk) then
      nv_ack <= '0'; nv_valid <= '0';
      if pwr = '1' and not powered then
        for i in 0 to 16#7FFFFF# loop
          case i mod 4 is
            when 0 => mem(i) := 16#5A#;
            when 1 => mem(i) := 16#A5#;
            when 2 => mem(i) := 16#3C#;
            when others => mem(i) := 16#C3#;
          end case;
        end loop;
        powered := true; rdy_t := 0; ctl := 0; pend := false; r_left := 0; w2 := false;
      elsif pwr = '0' then
        powered := false;
      end if;
      if powered and rdy_t < T_READY then rdy_t := rdy_t + 1; end if;
      ready <= '1' when powered and rdy_t >= T_READY else '0';
      if m_we = '1' then mem(to_integer(m_a)) := to_integer(unsigned(m_d)); end if;
      -- the PCM's worst case
      if PCM then
        if pcm_t = 95 then pcm_t := 0; pcm_due := true; else pcm_t := pcm_t + 1; end if;
      end if;
      if ctl /= 0 then ctl := ctl - 1; end if;
      -- a read's words
      if r_left /= 0 then
        r_left := r_left - 1;
        if r_left = 0 then
          if w2 then
            nv_valid <= '1'; nv_rdata <= word(r_a + 1); w2 := false;
          else
            nv_valid <= '1'; nv_rdata <= word(r_a);
            if r_n2 = '1' then w2 := true; r_left := 15; end if;   -- the second word: a second single read
          end if;
        end if;
      end if;
      if nv_req = '1' then
        pend := true; p_we := nv_we; p_n2 := nv_n2; p_a := to_integer(nv_addr); p_d := nv_wdata; p_be := nv_be;
      end if;
      -- the controller takes the next job when it is free: the PCM first
      if ctl = 0 then
        if pcm_due then
          pcm_due := false; ctl := 30;
        elsif pend then
          pend := false; nv_ack <= '1';
          if p_we = '1' then
            put(p_a, p_d(15 downto 0), p_be(1 downto 0));
            if p_n2 = '1' then put(p_a + 1, p_d(31 downto 16), p_be(3 downto 2)); end if;
            ctl := 15;                                 -- one transaction (part B: 15 clocks, one or two words)
            nw := nw + 1;
          else
            r_a := p_a; r_n2 := p_n2;
            r_left := 19;                              -- the first word 20 clocks behind the request
            if p_n2 = '1' then ctl := 30; else ctl := 15; end if;   -- part B: two single reads, 35
            nr := nr + 1;
          end if;
        end if;
      end if;
      reads <= nr; writes <= nw;
    end if;
    if dump'event and dump = '1' then
      file_open(df, DUMPF, write_mode);
      for i in 0 to 16#7FFFFF# loop
        write(df, character'val(mem(i)));
      end loop;
      file_close(df);
    end if;
  end process;
end architecture;
