-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- tb_hyperram_pkg: the test bench's queues and statistics (hdl/hyperram/README.md 2.2).
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

package tb_hyperram_pkg is
  type ev_t is record
    t, a, b, c, d : integer;      -- the meaning per queue (tb_hyperram.vhd)
  end record;
  type evq_pt is protected
    procedure push(e : ev_t);
    impure function empty return boolean;
    impure function head return ev_t;
    procedure pop;
  end protected;

  -- statistics: N_ST named slots, each count / max / sum; errors
  constant N_ST : natural := 24;
  type stats_pt is protected
    procedure add(i : natural; v : integer);
    impure function cnt(i : natural) return natural;
    impure function mx(i : natural) return integer;
    impure function mn(i : natural) return integer;
    procedure clear(i : natural);
    procedure error;
    impure function errors return natural;
  end protected;
end package;

package body tb_hyperram_pkg is
  type evq_pt is protected body
    type arr_t is array (0 to 8191) of ev_t;
    variable q : arr_t;
    variable h, n : natural := 0;
    procedure push(e : ev_t) is
    begin
      assert n < 8192 report "tb: queue full" severity failure;
      q((h + n) mod 8192) := e; n := n + 1;
    end procedure;
    impure function empty return boolean is
    begin
      return n = 0;
    end function;
    impure function head return ev_t is
    begin
      return q(h);
    end function;
    procedure pop is
    begin
      h := (h + 1) mod 8192; n := n - 1;
    end procedure;
  end protected body;

  type stats_pt is protected body
    type iarr is array (0 to N_ST - 1) of integer;
    variable c, m, l : iarr := (others => 0);
    variable e : natural := 0;
    procedure add(i : natural; v : integer) is
    begin
      if c(i) = 0 or v > m(i) then m(i) := v; end if;
      if c(i) = 0 or v < l(i) then l(i) := v; end if;
      c(i) := c(i) + 1;
    end procedure;
    impure function cnt(i : natural) return natural is begin return c(i); end function;
    impure function mx(i : natural) return integer is begin return m(i); end function;
    impure function mn(i : natural) return integer is begin return l(i); end function;
    procedure clear(i : natural) is begin c(i) := 0; m(i) := 0; l(i) := 0; end procedure;
    procedure error is begin e := e + 1; end procedure;
    impure function errors return natural is begin return e; end function;
  end protected body;
end package body;

library work;
use work.tb_hyperram_pkg.all;
package tb_hyperram_sv is
  shared variable q_pcm, q_nv, q_cpu : evq_pt;
  shared variable st : stats_pt;
  shared variable shadow : work.hyperram_dev_pkg.mem_pt;   -- what each byte should hold (byte address 2 w + ab)
end package;
