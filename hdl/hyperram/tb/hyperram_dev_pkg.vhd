-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- hyperram_dev_pkg: the device model's memory and its violation count, shared with the test benches
-- (hdl/hyperram/README.md 2.1). The array is sparse (4 KiB pages allocated on the first write); a byte never written
-- reads init_byte(address), a function of all address bits, so a bench can check any read without loading anything.
-- Byte address 2 w = byte A of word w (the first byte on the bus), 2 w + 1 = byte B: the controller's mapping; the
-- model itself stores words as A / B and knows nothing of byte addresses.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

package hyperram_dev_pkg is
  function init_byte(a : natural) return std_logic_vector;     -- a: byte address 0 .. 2**23 - 1

  type mem_pt is protected
    procedure write_ab(wa : natural; ab : natural; v : std_logic_vector(7 downto 0));   -- ab: 0 = A, 1 = B
    impure function read_ab(wa : natural; ab : natural) return std_logic_vector;
    procedure violation;
    impure function violations return natural;
    procedure count(kind : natural);                                                     -- transactions by kind
    impure function counted(kind : natural) return natural;
  end protected;
end package;

package body hyperram_dev_pkg is
  function init_byte(a : natural) return std_logic_vector is
    variable u : unsigned(22 downto 0) := to_unsigned(a, 23);
    variable s : unsigned(7 downto 0);
  begin
    s := u(7 downto 0) + (u(14 downto 8) & '1') + ("0" & u(22 downto 16)) + x"35";
    return std_logic_vector(s xor (u(22 downto 15)));
  end function;

  type mem_pt is protected body
    type page_t is array (0 to 4095) of std_logic_vector(7 downto 0);   -- 4 KiB of byte addresses
    type page_p is access page_t;
    type dir_t is array (0 to 2047) of page_p;                           -- 8 MiB
    variable dir  : dir_t;
    variable nv   : natural := 0;
    type cnt_t is array (0 to 7) of natural;
    variable cnts : cnt_t := (others => 0);

    procedure write_ab(wa : natural; ab : natural; v : std_logic_vector(7 downto 0)) is
      constant a : natural := 2 * wa + ab;
    begin
      if dir(a / 4096) = null then
        dir(a / 4096) := new page_t;
        for i in 0 to 4095 loop dir(a / 4096)(i) := init_byte((a / 4096) * 4096 + i); end loop;
      end if;
      dir(a / 4096)(a mod 4096) := v;
    end procedure;

    impure function read_ab(wa : natural; ab : natural) return std_logic_vector is
      constant a : natural := 2 * wa + ab;
    begin
      if dir(a / 4096) = null then return init_byte(a); end if;
      return dir(a / 4096)(a mod 4096);
    end function;

    procedure violation is
    begin
      nv := nv + 1;
    end procedure;

    impure function violations return natural is
    begin
      return nv;
    end function;

    procedure count(kind : natural) is
    begin
      cnts(kind) := cnts(kind) + 1;
    end procedure;

    impure function counted(kind : natural) return natural is
    begin
      return cnts(kind);
    end function;
  end protected body;
end package body;

library work;
use work.hyperram_dev_pkg.all;

package hyperram_dev_mem is
  shared variable dev_mem : mem_pt;
end package;
