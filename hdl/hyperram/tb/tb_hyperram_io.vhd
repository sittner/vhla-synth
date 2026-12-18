-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- tb_hyperram_io: the unit `hyperram` through the real I/O layer hyperram_io (UNISIM ODDR, IOBUF, ISERDESE2) on the
-- device model, in Vivado's simulator (hdl/hyperram/README.md 2.4). It checks what the GHDL benches take from
-- hyperram_pins: the ISERDESE2's bit order and its delay (RX_DLY, measured and printed), the output edges. Stimulus:
-- the initialisation (ID0, CR0 read back), CPU byte writes and reads, PCM pairs (one two-word read, two single reads),
-- writer reads, all checked against init_byte and the writes. "RESULT PASS" or "RESULT FAIL".
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use std.textio.all;
use work.hyperram_pkg.all;
use work.hyperram_dev_pkg.all;
use work.hyperram_dev_mem.all;

entity tb_hyperram_io is
  generic (RX_DLY : positive := 3; TCKD_MIN : time := 1 ns; TCKD_MAX : time := 7 ns);
end entity;

architecture sim of tb_hyperram_io is
  constant TCLK : time := 10172526 fs;
  signal clk, clk270, clk3x : std_logic := '0';
  signal rst : std_logic := '1';
  signal done : boolean := false;
  signal pcm_req, pcm_valid, hy_req, hy_we, hy_valid, nv_req, nv_valid, ready, err : std_logic := '0';
  signal pcm_addr : unsigned(18 downto 0) := (others => '0');
  signal pcm_data, nv_rdata, id0, cr0rb : std_logic_vector(15 downto 0);
  signal hy_addr : unsigned(22 downto 0) := (others => '0');
  signal hy_wdata, hy_rdata : std_logic_vector(7 downto 0) := x"00";
  signal nv_addr : unsigned(21 downto 0) := (others => '0');
  signal hr_cs_n, hr_rst_n, hr_ck_en, hr_dq_oe, hr_rwds_oe, hr_rwds_a, hr_rwds_b : std_logic;
  signal hr_dq_a, hr_dq_b : std_logic_vector(7 downto 0);
  signal s_rwds : std_logic_vector(5 downto 0);
  signal s_dq : std_logic_vector(47 downto 0);
  signal pin_ck, pin_cs_n, pin_rst_n, pin_rwds : std_logic;
  signal pin_dq : std_logic_vector(7 downto 0);
  signal nerr : natural := 0;
  signal meas_go : boolean := false;
begin
  clk    <= not clk after TCLK / 2 when not done;
  clk270 <= transport clk after 3 * TCLK / 4;
  clk3x  <= not clk3x after TCLK / 6 when not done;

  dut : entity work.hyperram
    generic map (RX_DLY => RX_DLY)
    port map (clk => clk, rst => rst, pcm_req => pcm_req, pcm_addr => pcm_addr, pcm_valid => pcm_valid,
              pcm_data => pcm_data, hy_req => hy_req, hy_we => hy_we, hy_addr => hy_addr, hy_wdata => hy_wdata,
              hy_valid => hy_valid, hy_rdata => hy_rdata, nv_req => nv_req, nv_addr => nv_addr,
              nv_valid => nv_valid, nv_rdata => nv_rdata, ready => ready, err => err, id0 => id0, cr0rb => cr0rb,
              hr_cs_n => hr_cs_n, hr_rst_n => hr_rst_n, hr_ck_en => hr_ck_en, hr_dq_oe => hr_dq_oe,
              hr_dq_a => hr_dq_a, hr_dq_b => hr_dq_b, hr_rwds_oe => hr_rwds_oe, hr_rwds_a => hr_rwds_a,
              hr_rwds_b => hr_rwds_b, s_rwds => s_rwds, s_dq => s_dq);

  io : entity work.hyperram_io
    port map (clk => clk, clk270 => clk270, clk3x => clk3x, rst => rst, hr_cs_n => hr_cs_n, hr_rst_n => hr_rst_n,
              hr_ck_en => hr_ck_en, hr_dq_oe => hr_dq_oe, hr_dq_a => hr_dq_a, hr_dq_b => hr_dq_b,
              hr_rwds_oe => hr_rwds_oe, hr_rwds_a => hr_rwds_a, hr_rwds_b => hr_rwds_b, s_rwds => s_rwds,
              s_dq => s_dq, pin_ck => pin_ck, pin_cs_n => pin_cs_n, pin_rst_n => pin_rst_n, pin_dq => pin_dq,
              pin_rwds => pin_rwds);

  dev : entity work.hyperram_dev
    generic map (TCKD_MIN => TCKD_MIN, TCKD_MAX => TCKD_MAX, TX_PRE => 1.58 ns)
    port map (cs_n => pin_cs_n, ck => pin_ck, reset_n => pin_rst_n, dq => pin_dq, rwds => pin_rwds);

  -- the ISERDES's delay: the pin clock in which RWDS first rises in a read's data, against the clock in which the
  -- samples show it (README 3.3: RX_DLY = the difference)
  meas : process
    variable l : line;
    variable tp, ts : integer;
  begin
    wait until meas_go;
    wait until rising_edge(pin_rwds) and pin_cs_n = '0';      -- a read's first data edge (CA's RWDS rises from 'W')
    tp := (now - TCLK / 2) / TCLK;                     -- the clock (edge index) whose cycle holds the rise
    loop
      wait until rising_edge(clk);
      wait for 1 ps;
      exit when s_rwds /= "000000";
    end loop;
    ts := (now - TCLK / 2) / TCLK;
    write(l, string'("io: RWDS rose at the pin in clock ") & integer'image(tp) & ", seen in the samples in clock " &
          integer'image(ts) & " (" & to_string(s_rwds) & "): RX_DLY = " & integer'image(ts - tp));
    writeline(output, l);
    wait;
  end process;

  main : process
    variable l : line;
    variable a : natural;
    variable w : std_logic_vector(15 downto 0);
    procedure say(s : string) is begin write(l, s); writeline(output, l); end procedure;
    procedure bad(s : string) is begin nerr <= nerr + 1; say("ERROR " & s); wait for 0 ns; end procedure;
    procedure clk1 is begin wait until rising_edge(clk); wait for 1 ps; end procedure;
    impure function byte(x : natural) return std_logic_vector is
    begin
      return dev_mem.read_ab(x / 2, x mod 2);
    end function;
    procedure cpu(we : std_logic; x : natural; d : std_logic_vector(7 downto 0)) is
    begin
      hy_req <= '1'; hy_we <= we; hy_addr <= to_unsigned(x, 23); hy_wdata <= d;
      clk1; hy_req <= '0';
      if we = '0' then
        loop clk1; exit when hy_valid = '1'; end loop;
        if hy_rdata /= byte(x) then bad("CPU read " & to_hstring(to_unsigned(x, 23)) & " = " & to_hstring(hy_rdata) & ", device " & to_hstring(byte(x))); end if;
      else
        for i in 1 to 20 loop clk1; end loop;
      end if;
    end procedure;
    procedure pcm(w1, w2 : natural) is
      variable n : natural := 0;
    begin
      pcm_req <= '1'; pcm_addr <= to_unsigned(w1, 19); clk1; pcm_req <= '0'; clk1;
      pcm_req <= '1'; pcm_addr <= to_unsigned(w2, 19); clk1; pcm_req <= '0';
      for i in 1 to 80 loop
        if pcm_valid = '1' then
          a := w1 when n = 0 else w2;
          w := byte(2 * a + 1) & byte(2 * a);
          if pcm_data /= w then bad("PCM " & to_hstring(to_unsigned(a, 19)) & " = " & to_hstring(pcm_data) & ", device " & to_hstring(w)); end if;
          n := n + 1;
        end if;
        clk1;
      end loop;
      if n /= 2 then bad("PCM: " & integer'image(n) & " answers"); end if;
    end procedure;
  begin
    for i in 1 to 8 loop clk1; end loop;
    rst <= '0';
    wait until ready = '1' for 200 us;
    clk1;
    say("io: ready; ID0 " & to_hstring(id0) & " CR0 " & to_hstring(cr0rb));
    if id0 /= x"0C83" or cr0rb /= CR0_VAL then bad("ID0 / CR0 read back"); end if;
    for i in 0 to 31 loop
      cpu('1', 16#100000# + 3 * i, std_logic_vector(to_unsigned(16#5A# + 7 * i, 8)));
    end loop;
    meas_go <= true;
    for i in 0 to 31 loop
      cpu('0', 16#100000# + 3 * i, x"00");
      cpu('0', 16#100000# + 3 * i + 1, x"00");
    end loop;
    for i in 0 to 15 loop
      pcm(16#20000# + 5 * i, 16#20001# + 5 * i);
      pcm(16#20000# + 5 * i, 16#40000# + 5 * i);
    end loop;
    for i in 0 to 15 loop
      nv_req <= '1'; nv_addr <= to_unsigned(16#54000# + 9 * i, 22); clk1; nv_req <= '0';
      loop clk1; exit when nv_valid = '1'; end loop;
      a := 16#54000# + 9 * i;
      if nv_rdata /= byte(2 * a + 1) & byte(2 * a) then bad("writer read"); end if;
    end loop;
    if err /= '0' then bad("err set"); end if;
    say("io: device " & integer'image(dev_mem.counted(0)) & " reads, " & integer'image(dev_mem.counted(2)) &
        " writes; " & integer'image(dev_mem.violations) & " protocol violations");
    clk1;
    if nerr = 0 and dev_mem.violations = 0 then say("RESULT PASS"); else say("RESULT FAIL"); end if;
    done <= true;
    wait;
  end process;
end architecture;
