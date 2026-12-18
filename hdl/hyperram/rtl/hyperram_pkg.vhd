-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- hyperram_pkg: the job record between the arbiter and the controller core, the client tags, the command-address
-- word and the configuration register value (hdl/hyperram/README.md 1, 3). Page numbers: the ISSI data sheet
-- IS66/67WVH8M8ALL/BLL Rev. B2 (09/21/2018).
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

package hyperram_pkg is
  -- the client a read answer goes back to
  subtype tag_t is std_logic_vector(1 downto 0);
  constant TAG_INIT : tag_t := "00";   -- the controller's own reads after the CR0 write (ID0, CR0 read back)
  constant TAG_PCM  : tag_t := "01";
  constant TAG_CPU  : tag_t := "10";
  constant TAG_NV   : tag_t := "11";

  -- one transaction (README 3): a word address of the device (4 M words, p. 17 Table 4.1), data words in bus order:
  -- bits 15-8 = byte A (the first byte of the word, on CK rising), 7-0 = byte B (p. 10 note 4, p. 11 Table 3.4)
  type job_t is record
    rd   : std_logic;                       -- 1 read, 0 write (CA[47], p. 10 Table 3.3)
    reg  : std_logic;                       -- 1 register space (CA[46])
    n2   : std_logic;                       -- two words (linear burst), else one; a write's second word is wd2
    wa   : unsigned(21 downto 0);           -- word address; register space: CA[24] = wa(11), CA[0] = wa(0) (p. 17 Table 5.1)
    wd   : std_logic_vector(15 downto 0);   -- write data, bus order
    mask : std_logic_vector(1 downto 0);    -- write mask: bit 1 masks byte A, bit 0 byte B (RWDS high = masked, p. 12)
    tag  : tag_t;
    bsel : std_logic;                       -- CPU reads: 0 = byte A (even address), 1 = byte B (odd)
    wd2  : std_logic_vector(15 downto 0);   -- writes with n2: the second word, bus order
    mask2: std_logic_vector(1 downto 0);    -- and its mask
  end record;
  constant JOB_NONE : job_t := ('0', '0', '0', (others => '0'), (others => '0'), "00", TAG_INIT, '0', x"0000", "00");

  -- register addresses as word addresses (p. 17 Table 5.1: CR0 = CA1 0100h -> CA[24])
  constant WA_ID0 : unsigned(21 downto 0) := to_unsigned(16#000#, 22);
  constant WA_CR0 : unsigned(21 downto 0) := to_unsigned(16#800#, 22);

  -- CR0 (p. 19 - 20 Table 5.4): 15 = 1 normal (no deep power down), 14-12 = 000 drive strength 34 ohm (the default),
  -- 11-8 = 1111 reserved (written 1), 7-4 = 1111 initial latency 4 clocks, 3 = 1 fixed latency (2 x), 2 = 1 legacy
  -- wrap, 1-0 = 11 wrap 32 bytes (the default; this controller uses linear bursts only)
  constant CR0_VAL : std_logic_vector(15 downto 0) := x"8FFF";

  -- the 48-bit command-address word (p. 9 Table 3.2, p. 10 Table 3.3): CA[47] R/W#, CA[46] AS, CA[45] burst type
  -- (1 = linear), CA[44:16] word address bits 31-3, CA[15:3] reserved 0, CA[2:0] word address bits 2-0
  function ca_of(j : job_t) return std_logic_vector;
  function b2n(b : boolean) return natural;
  function b2s(b : boolean) return std_logic;
end package;

package body hyperram_pkg is
  function ca_of(j : job_t) return std_logic_vector is
    variable ca : std_logic_vector(47 downto 0) := (others => '0');
  begin
    ca(47) := j.rd;
    ca(46) := j.reg;
    ca(45) := '1';
    ca(34 downto 16) := std_logic_vector(j.wa(21 downto 3));
    ca(2 downto 0) := std_logic_vector(j.wa(2 downto 0));
    return ca;
  end function;
  function b2n(b : boolean) return natural is
  begin
    if b then return 1; else return 0; end if;
  end function;
  function b2s(b : boolean) return std_logic is
  begin
    if b then return '1'; else return '0'; end if;
  end function;
end package body;
