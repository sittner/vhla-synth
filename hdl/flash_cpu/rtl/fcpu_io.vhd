-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- fcpu_io: the hardware around the flash CPU's core (docs/system.md 7.4.2 "hardware"; the register map is
-- fw/flash/hw.h): the answer to the core's I/O request (fcpu_dbus's io_* port: one request at a time, `io_req` one
-- clock with the operands held until the next request; `io_ack` one clock with `io_rdata`).
--
--   8000 0000 - 807F FFFF  the HyperRAM window (fcpu_hr)
--   9000 0000 - 9000 1FFF  the mask ROM's block RAM through the CPU core's second port (upd78312_core: a byte write is
--                          committed at the next H, the word at mrom_ra is read at every H without a write): a store
--                          waits for the H of the store before it; a load sets mrom_ra, waits for an H, takes the
--                          word in the clock behind it
--   9100 0000 - 9100 FFFF  the EPROM's block RAM through mem_eprom's second port (registered read: the byte two
--                          clocks behind the address); stores below 2000H are dropped (that part is in the HyperRAM)
--   FFFF F800 - FFFF FFFF  the registers (offsets below); every register answers in the clock behind the request
--                          (the CRC unit's and the page buffer's waits apart), unused offsets read 0, writes dropped
--     000 SPI_DATA  004 SPI_CTRL (fcpu_spi)     008 CRC  00C CRC_IN8  010 CRC_IN32 (fcpu_crc; a SPI data read feeds
--     its byte too)   014 TIMER (clocks since rst)   018 HR_STAT bit 0   01C CNT_TONE  020 CNT_CARD (the stores'
--     strobes; the card's counted only while the card register is mounted and writable)   024 CARD_BASE (6 bits)
--     028 CARD_REG (bit 1 mounted, bit 0 writable: levels)   02C SETTINGS   030 MAIN
--     (W bit 0 hold the main CPU in reset, bit 1 a reboot pulse into the boot ROM (the hold cleared); R bit 0 hold,
--     bit 2 `boot`)   034 PFAIL (bit 0 the power-fail input low: synchronised, filtered)   040-058, 700-7FF the
--     channel (fcpu_chan)   0FC MARK (W: `mark` one clock with the value; the benches' marks, open in the instrument)
-- Everything else of the 4 GiB space answers at once (reads 0): the program never goes there.
--
-- The power-fail input (7.4.2 "The power-fail input"): `pfail_n` from the pin (1 = supply good; the pin's pull-up
-- reads 1 when open) through two synchronising flip-flops, then the filter: the filtered value takes the
-- synchronised one only after it has stood FILT clocks unchanged (1 ms = 98 304 clocks). After rst the filtered value
-- is "low" [O]: the flash CPU's first look holds the main CPU until the input has been high for 1 ms (7.4.2 "Low at
-- power-on": "the main CPU stays in reset until it is high").
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity fcpu_io is
  generic (FILT : positive := 98304; N2_WR : boolean := true; PRE : natural := 8;
           GFAULT : natural := 0; CFAULT : natural := 0; IFAULT : natural := 0);   -- the planted faults: fcpu_spi's,
                                                         -- fcpu_chan's, this block's (1 the card counter not gated, 2 no filter)
  port (
    clk, rst   : in  std_logic;
    io_req     : in  std_logic;
    io_we      : in  std_logic;
    io_be      : in  std_logic_vector(3 downto 0);
    io_addr    : in  std_logic_vector(31 downto 0);
    io_wdata   : in  std_logic_vector(31 downto 0);
    io_ack     : out std_logic;
    io_rdata   : out std_logic_vector(31 downto 0);
    boot       : in  std_logic;
    spi_sck, spi_cs_n, spi_mosi : out std_logic;
    spi_miso   : in  std_logic;
    nv_req     : out std_logic;
    nv_we      : out std_logic;
    nv_n2      : out std_logic;
    nv_addr    : out unsigned(21 downto 0);
    nv_wdata   : out std_logic_vector(31 downto 0);
    nv_be      : out std_logic_vector(3 downto 0);
    nv_ack     : in  std_logic;
    nv_valid   : in  std_logic;
    nv_rdata   : in  std_logic_vector(15 downto 0);
    hy_ready   : in  std_logic;
    mrom_we    : out std_logic;
    mrom_wa    : out unsigned(12 downto 0);
    mrom_wd    : out unsigned(7 downto 0);
    mrom_ra    : out unsigned(12 downto 0);
    mrom_rq    : in  unsigned(15 downto 0);
    mrom_h     : in  std_logic;
    ep_we      : out std_logic;
    ep_a       : out unsigned(15 downto 0);
    ep_wd      : out std_logic_vector(7 downto 0);
    ep_q       : in  std_logic_vector(7 downto 0);
    st_tone    : in  std_logic;
    st_card    : in  std_logic;
    card_base  : out unsigned(5 downto 0);
    card_mnt   : out std_logic;
    card_wrt   : out std_logic;
    settings   : out std_logic_vector(7 downto 0);
    main_hold  : out std_logic;
    main_reboot: out std_logic;
    pfail_n    : in  std_logic;
    mc_a       : in  unsigned(3 downto 0);
    mc_wr      : in  std_logic;
    mc_rd      : in  std_logic;
    mc_wdata   : in  std_logic_vector(7 downto 0);
    mc_rdata   : out std_logic_vector(7 downto 0);
    failure    : out std_logic;
    mark       : out std_logic;
    mark_val   : out std_logic_vector(31 downto 0);
    cnt_rd     : out std_logic_vector(1 downto 0)    -- a read of R_CNT_TONE (0) / R_CNT_CARD (1) (the benches' counter gap)
  );
end entity;

architecture rtl of fcpu_io is
  type tgt_t is (T_REG, T_HR, T_MROM, T_EPROM, T_NONE);
  signal pend   : std_logic := '0';                      -- a request not answered yet
  signal tgt_r  : tgt_t;
  signal ack_q  : std_logic := '0';
  signal rd_q   : std_logic_vector(31 downto 0) := (others => '0');
  signal off    : natural range 0 to 511;                -- the register's word offset (io_addr bits 10-2)
  signal act    : std_logic;                             -- the request is open in this clock
  -- the registers
  signal timer  : unsigned(31 downto 0) := (others => '0');
  signal cnt_t, cnt_c : unsigned(31 downto 0) := (others => '0');
  signal cbase  : unsigned(5 downto 0) := (others => '0');
  signal creg   : std_logic_vector(1 downto 0) := "00";
  signal sets   : std_logic_vector(7 downto 0) := x"00";
  signal hold, reboot : std_logic := '0';
  signal mk     : std_logic := '0';
  signal crd    : std_logic_vector(1 downto 0) := "00";
  signal mkv    : std_logic_vector(31 downto 0) := (others => '0');
  signal pf_s1, pf_s2 : std_logic := '1';
  signal pf_f   : std_logic := '0';                      -- the filtered input: 1 = supply good
  signal pf_n   : natural range 0 to FILT := 0;
  -- the SPI master, the CRC unit, the channel, the HyperRAM client
  signal s_wd, s_rd, s_wc : std_logic;
  signal s_rxd  : std_logic_vector(7 downto 0);
  signal s_busy, s_ovr, s_ref, s_sel, s_auto : std_logic;
  signal c_rst, c_in8, c_in32, c_busy : std_logic;
  signal c_din, c_val : std_logic_vector(31 downto 0);
  signal ch_req, ch_wait : std_logic;
  signal ch_rdata : std_logic_vector(31 downto 0);
  signal h_req, h_ack : std_logic;
  signal h_rdata : std_logic_vector(31 downto 0);
  -- the mask ROM, the EPROM
  signal mw_p   : std_logic := '0';                      -- a store waits for its H in the core
  signal m_st   : natural range 0 to 3 := 0;
  signal e_st   : natural range 0 to 3 := 0;
  signal reg_go : std_logic;                             -- a register request answered in this clock
  signal is_ch, is_crc : std_logic;
begin
  -- the target of the request (io_addr is held from io_req to the answer)
  tgt_r <= T_HR    when io_addr(31 downto 23) = x"80" & '0' else
           T_MROM  when io_addr(31 downto 13) = x"9000" & "000" else
           T_EPROM when io_addr(31 downto 16) = x"9100" else
           T_REG   when io_addr(31 downto 11) = (31 downto 11 => '1') else
           T_NONE;
  off    <= to_integer(unsigned(io_addr(10 downto 2)));
  act    <= io_req or pend;
  is_ch  <= '1' when (off >= 16#40# / 4 and off <= 16#58# / 4) or off >= 16#700# / 4 else '0';
  is_crc <= '1' when off = 16#000# / 4 or (off >= 16#008# / 4 and off <= 16#010# / 4) else '0';
  -- a register answers unless the CRC unit works off a word (its registers, the SPI data register) or the page
  -- buffer's write port is the main CPU's in this clock
  reg_go <= '1' when act = '1' and tgt_r = T_REG and not (is_crc = '1' and c_busy = '1')
                     and not (is_ch = '1' and ch_wait = '1') else '0';

  s_wd   <= reg_go and io_we when off = 0 else '0';
  s_rd   <= reg_go and not io_we when off = 0 else '0';
  s_wc   <= reg_go and io_we when off = 1 else '0';
  c_rst  <= reg_go and io_we when off = 2 else '0';
  c_in8  <= (reg_go and io_we) or s_rd when off = 3 else s_rd;
  c_in32 <= reg_go and io_we when off = 4 else '0';
  c_din  <= x"000000" & s_rxd when s_rd = '1' else io_wdata;
  ch_req <= act when tgt_r = T_REG and is_ch = '1' else '0';
  h_req  <= io_req when tgt_r = T_HR else '0';

  u_spi : entity work.fcpu_spi
    generic map (PRE => PRE, FAULT => GFAULT)
    port map (clk => clk, rst => rst, boot => boot, wr_data => s_wd, rd_data => s_rd, wr_ctrl => s_wc,
              wdata => io_wdata(7 downto 0), rxd => s_rxd, busy => s_busy, ovr => s_ovr, refused => s_ref,
              sel => s_sel, auto => s_auto, sck => spi_sck, cs_n => spi_cs_n, mosi => spi_mosi, miso => spi_miso);
  u_crc : entity work.fcpu_crc
    port map (clk => clk, rst => rst, restart => c_rst, in8 => c_in8, in32 => c_in32, din => c_din, busy => c_busy,
              crc => c_val);
  u_chan : entity work.fcpu_chan
    generic map (FAULT => CFAULT)
    port map (clk => clk, rst => rst, mc_a => mc_a, mc_wr => mc_wr, mc_rd => mc_rd, mc_wdata => mc_wdata,
              mc_rdata => mc_rdata, f_req => ch_req, f_we => io_we, f_be => io_be,
              f_a => unsigned(io_addr(10 downto 2)), f_wdata => io_wdata, f_wait => ch_wait, f_rdata => ch_rdata,
              failure => failure);
  u_hr : entity work.fcpu_hr
    generic map (N2_WR => N2_WR)
    port map (clk => clk, rst => rst, req => h_req, we => io_we, be => io_be, a => unsigned(io_addr(22 downto 0)),
              wdata => io_wdata, ack => h_ack, rdata => h_rdata, nv_req => nv_req, nv_we => nv_we, nv_n2 => nv_n2,
              nv_addr => nv_addr, nv_wdata => nv_wdata, nv_be => nv_be, nv_ack => nv_ack, nv_valid => nv_valid,
              nv_rdata => nv_rdata);

  process (clk)
    variable v : std_logic_vector(31 downto 0);
  begin
    if rising_edge(clk) then
      ack_q <= '0'; reboot <= '0'; mk <= '0'; crd <= "00";
      mrom_we <= '0'; ep_we <= '0';
      timer <= timer + 1;
      if st_tone = '1' then cnt_t <= cnt_t + 1; end if;
      if st_card = '1' and (creg = "11" or IFAULT = 1) then cnt_c <= cnt_c + 1; end if;
      -- the power-fail input
      pf_s1 <= pfail_n; pf_s2 <= pf_s1;
      if pf_s2 = pf_f then pf_n <= 0;
      elsif pf_n = FILT - 1 or IFAULT = 2 then pf_f <= pf_s2; pf_n <= 0;
      else pf_n <= pf_n + 1; end if;
      if mrom_h = '1' then mw_p <= '0'; end if;

      if io_req = '1' then pend <= '1'; end if;
      -- the registers
      if reg_go = '1' then
        pend <= '0'; ack_q <= '1';
        v := (others => '0');
        if io_we = '1' then
          case off is
            when 16#024# / 4 => cbase <= unsigned(io_wdata(5 downto 0));
            when 16#028# / 4 => creg <= io_wdata(1 downto 0);
            when 16#02C# / 4 => sets <= io_wdata(7 downto 0);
            when 16#030# / 4 =>
              hold <= io_wdata(0);
              if io_wdata(1) = '1' then hold <= '0'; reboot <= '1'; end if;
            when 16#0FC# / 4 => mk <= '1'; mkv <= io_wdata;
            when others => null;
          end case;
        else
          case off is
            when 16#000# / 4 => v(7 downto 0) := s_rxd;
            when 16#004# / 4 => v(31) := s_busy; v(6) := s_ovr; v(5) := s_ref; v(1) := s_auto; v(0) := s_sel;
            when 16#008# / 4 => v := c_val;
            when 16#014# / 4 => v := std_logic_vector(timer);
            when 16#018# / 4 => v(0) := hy_ready;
            when 16#01C# / 4 => v := std_logic_vector(cnt_t); crd <= "01";
            when 16#020# / 4 => v := std_logic_vector(cnt_c); crd <= "10";
            when 16#024# / 4 => v(5 downto 0) := std_logic_vector(cbase);
            when 16#028# / 4 => v(1 downto 0) := creg;
            when 16#02C# / 4 => v(7 downto 0) := sets;
            when 16#030# / 4 => v(2) := boot; v(0) := hold;
            when 16#034# / 4 => v(0) := not pf_f;
            when others =>
              if is_ch = '1' then v := ch_rdata; end if;
          end case;
        end if;
        rd_q <= v;
      end if;
      -- the HyperRAM
      if h_ack = '1' then pend <= '0'; ack_q <= '1'; rd_q <= h_rdata; end if;
      -- the mask ROM: a store (after the one before reached its H); a load: the address, an H, the word
      if act = '1' and tgt_r = T_MROM then
        case m_st is
          when 0 =>
            if mw_p = '0' then
              if io_we = '1' then
                mrom_we <= '1'; mrom_wa <= unsigned(io_addr(12 downto 0));
                for l in 0 to 3 loop
                  if io_be(l) = '1' then mrom_wd <= unsigned(io_wdata(8 * l + 7 downto 8 * l)); end if;
                end loop;
                mw_p <= '1'; pend <= '0'; ack_q <= '1';
              else
                mrom_ra <= unsigned(io_addr(12 downto 0)); m_st <= 1;
              end if;
            end if;
          when 1 =>                                      -- mrom_ra stands: the next H reads it
            if mrom_h = '1' then m_st <= 2; end if;
          when others =>                                 -- the word read at that H
            v := (others => '0');
            for l in 0 to 3 loop
              if io_addr(0) = '1' then v(8 * l + 7 downto 8 * l) := std_logic_vector(mrom_rq(15 downto 8));
              else v(8 * l + 7 downto 8 * l) := std_logic_vector(mrom_rq(7 downto 0)); end if;
            end loop;
            rd_q <= v; pend <= '0'; ack_q <= '1'; m_st <= 0;
        end case;
      end if;
      -- the EPROM
      if act = '1' and tgt_r = T_EPROM then
        case e_st is
          when 0 =>
            ep_a <= unsigned(io_addr(15 downto 0));
            for l in 0 to 3 loop
              if io_be(l) = '1' then ep_wd <= io_wdata(8 * l + 7 downto 8 * l); end if;
            end loop;
            if io_we = '1' then
              if io_addr(15 downto 13) /= "000" then ep_we <= '1'; end if;
              pend <= '0'; ack_q <= '1';
            else
              e_st <= 1;
            end if;
          when 1 => e_st <= 2;                            -- the RAM's address register
          when others =>
            rd_q <= ep_q & ep_q & ep_q & ep_q; pend <= '0'; ack_q <= '1'; e_st <= 0;
        end case;
      end if;
      if act = '1' and tgt_r = T_NONE then pend <= '0'; ack_q <= '1'; rd_q <= (others => '0'); end if;

      if rst = '1' then
        pend <= '0'; ack_q <= '0'; timer <= (others => '0'); cnt_t <= (others => '0'); cnt_c <= (others => '0');
        cbase <= (others => '0'); creg <= "00"; sets <= x"00"; hold <= '0'; reboot <= '0';
        pf_s1 <= '1'; pf_s2 <= '1'; pf_f <= '0'; pf_n <= 0; mw_p <= '0'; m_st <= 0; e_st <= 0;
      end if;
    end if;
  end process;

  io_ack      <= ack_q;
  io_rdata    <= rd_q;
  card_base   <= cbase;
  card_mnt    <= creg(1);
  card_wrt    <= creg(0);
  settings    <= sets;
  main_hold   <= hold;
  main_reboot <= reboot;
  mark        <= mk;
  mark_val    <= mkv;
  cnt_rd      <= crd;
end architecture;
