-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- d550_keys: the key returns R0-R7 through one 74HC165 on the carrier (docs/system.md 7.4.3, hdl/d550/README.md 1.4).
-- One read per write of F93F: T_SETTLE clocks behind the write strobe one load pulse (SH/LD low for one slot), then
-- eight slots with CLK high in their second half; QH is sampled by the edge that raises CLK (R7 first: it is on QH after
-- the load without a clock), shifted in from the right, and the byte goes to the result register after the eighth
-- sample. Between reads SH/LD stays high and CLK low. A write during a running read starts the wait again; a sequence
-- already running finishes its pins (no shortened pulse) but its byte is not taken.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity d550_keys is
  generic (
    T_SETTLE : natural := 394;    -- clocks from the write strobe to the first clock of SH/LD low (4.008 us)
    DIV      : natural := 12;     -- clocks per slot: one CLK period (8.192 MHz)
    SMP_SLOT : natural := 1       -- the slot of the first sample (1: the slot after the load). 0 is the planted fault
                                  -- of gate 3: every sample one bit early
  );
  port (
    clk      : in  std_logic;
    rst      : in  std_logic;
    wr       : in  std_logic;                      -- the F93F write strobe
    key_ld_n : out std_logic;                      -- the '165's SH/LD
    key_clk  : out std_logic;                      -- the '165's CLK
    key_q    : in  std_logic;                      -- the '165's QH
    ret      : out std_logic_vector(7 downto 0);   -- the last byte taken (FFH after reset)
    busy     : out std_logic                       -- a wait or a sequence runs (the testbench's idle skip)
  );
end entity;

architecture rtl of d550_keys is
  signal wrun, srun, sval : std_logic := '0';
  signal wcnt  : unsigned(9 downto 0) := (others => '0');
  signal ph    : unsigned(3 downto 0) := (others => '0');
  signal slot  : unsigned(3 downto 0) := (others => '0');
  signal sh    : std_logic_vector(7 downto 0) := (others => '1');
  signal res   : std_logic_vector(7 downto 0) := (others => '1');
  signal ld_q  : std_logic := '1';
  signal ck_q  : std_logic := '0';
begin
  assert T_SETTLE > 9 * DIV report "d550_keys: T_SETTLE must exceed one sequence (9 slots)" severity failure;

  process (clk)
  begin
    if rising_edge(clk) then
      -- the settling wait
      if wr = '1' then
        wrun <= '1'; wcnt <= to_unsigned(1, wcnt'length); sval <= '0';
      elsif wrun = '1' then
        if wcnt = T_SETTLE - 1 then                  -- SH/LD low from the next clock: slot 0
          wrun <= '0'; srun <= '1'; sval <= '1'; ph <= (others => '0'); slot <= (others => '0'); ld_q <= '0';
        else
          wcnt <= wcnt + 1;
        end if;
      end if;
      -- the load and shift sequence
      if srun = '1' then
        if ph = DIV / 2 - 1 then
          if slot >= SMP_SLOT and slot < SMP_SLOT + 8 then
            sh <= sh(6 downto 0) & key_q;            -- the bit on QH, before this edge's CLK reaches the '165
            if slot = SMP_SLOT + 7 and sval = '1' and wr = '0' then
              res <= sh(6 downto 0) & key_q;
            end if;
          end if;
          if slot >= 1 then
            ck_q <= '1';
          end if;
        end if;
        if ph = DIV - 1 then
          ph <= (others => '0'); slot <= slot + 1; ck_q <= '0';
          if slot = 0 then
            ld_q <= '1';
          end if;
          if slot = 8 then
            srun <= '0';
          end if;
        else
          ph <= ph + 1;
        end if;
      end if;
      if rst = '1' then
        wrun <= '0'; srun <= '0'; sval <= '0'; wcnt <= (others => '0'); ph <= (others => '0');
        slot <= (others => '0'); res <= (others => '1'); ld_q <= '1'; ck_q <= '0';
      end if;
    end if;
  end process;

  key_ld_n <= ld_q;
  key_clk  <= ck_q;
  ret      <= res;
  busy     <= wrun or srun;
end architecture;
