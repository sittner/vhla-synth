-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- hyperram_pcm: the adapter between the LA32's PCM port and the arbiter (docs/system.md 7.8; hdl/hyperram/README.md
-- 3.4). The LA32 requests a PCM slot's two words two clocks apart (pcm_req one clock, pcm_addr the word address =
-- byte address bits 19-1); the adapter waits for the second request and makes one two-word read when the second word
-- is the first + 1 and both lie in one row of the device (512 words, p. 17 Table 4.1: a linear burst that crosses a
-- row may be held up by the device, p. 13), else two single reads. A first request without a second within two
-- clocks is read alone. The answers go back in request order (the arbiter's PCM answers).
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.hyperram_pkg.all;

entity hyperram_pcm is
  generic (FAULT : natural := 0);    -- 20: every pair one two-word read; 21: two-word reads across a row too
  port (
    clk, rst  : in  std_logic;
    pcm_req   : in  std_logic;
    pcm_addr  : in  unsigned(18 downto 0);
    pj_valid  : out std_logic;
    pj_wa     : out unsigned(18 downto 0);
    pj_n2     : out std_logic;
    pj_take   : in  std_logic
  );
end entity;

architecture rtl of hyperram_pcm is
  signal w1  : std_logic := '0';                      -- a first request waits for its second
  signal a1  : unsigned(18 downto 0) := (others => '0');
  signal wc  : natural range 0 to 2 := 0;
  type q_t is array (0 to 1) of unsigned(19 downto 0); -- n2 & address
  signal q   : q_t := (others => (others => '0'));
  signal qn  : natural range 0 to 2 := 0;
begin
  pj_valid <= '1' when qn /= 0 else '0';
  pj_wa    <= q(0)(18 downto 0);
  pj_n2    <= q(0)(19);

  process (clk)
    variable nq : q_t;
    variable n  : natural range 0 to 3;
    variable nb : boolean;

    procedure push(x : unsigned(19 downto 0)) is
    begin
      assert n < 2 report "hyperram_pcm: queue overflow" severity failure;
      nq(n) := x; n := n + 1;
    end procedure;
  begin
    if rising_edge(clk) then
      nq := q; n := qn;
      if pj_take = '1' and n > 0 then
        nq(0) := nq(1); n := n - 1;
      end if;
      if pcm_req = '1' and w1 = '0' then
        a1 <= pcm_addr; w1 <= '1'; wc <= 0;
      elsif pcm_req = '1' then                          -- the second request: one read of two words, or two
        nb := pcm_addr = a1 + 1 and (a1(8 downto 0) /= "111111111" or FAULT = 21);
        if nb or FAULT = 20 then
          push('1' & a1);
        else
          push('0' & a1); push('0' & pcm_addr);
        end if;
        w1 <= '0';
      elsif w1 = '1' then
        if wc = 2 then push('0' & a1); w1 <= '0'; else wc <= wc + 1; end if;
      end if;
      q <= nq; qn <= n;
      if rst = '1' then
        w1 <= '0'; qn <= 0;
      end if;
    end if;
  end process;
end architecture;
