-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- fcpu_flash: the module's configuration flash with the write commands, for the flash CPU's program bench
-- (hdl/flash_cpu/README.md 4). Taken from an earlier flash model (n25q_model); what it models is unchanged (both parts, their commands, the
-- timing checks at the pins, the violations), with four changes for this bench:
--   - the whole 8 MiB array (an access type: the heap), loaded from the raw image IMG (shorter: the rest erased) and
--     written to DUMPF at a rising `dump`: the format of a JTAG read back, so fw/flash's fcpu-ref judges it;
--   - the residues of a cut are the classes of fw/flash/host/residues.c in its order: a program 0 none, 1 part (a
--     random part of the bits it takes to 0), 2 done; an erase 0 unchanged, 1 erased, 2 pages (some pages erased),
--     3 preprog (each page 00H or FFH), 4 random, 5 fewbits (erased but a few bits);
--   - the part comes back at a rising `pwr` (a power-on: no operation running, WEL 0, tVTR from then on), so a cut and
--     the next power-on are one run;
--   - PP / SE / 9F / 06 / 04 / 50 always modelled (no WR_EN), every PP / SE counted as a step.
-- The original header follows.
--
-- n25q_model: the module's configuration flash for simulation (hdl/boot/README.md 2, 6): the schematic's Micron
-- N25Q064A13ESE40F and the board's ISSI IS25LP064A (JEDEC 9D 60 17); the worse figure of each pair (hdl/boot/README.md
-- 2): READ's clock 50 MHz (ISSI fC), tCLQV 8 ns (ISSI tV at 30 pF), tCLQX 1 ns (Micron), the power-up 300 us (ISSI
-- tVCE, ISSI's IS25LP064A data sheet Rev. A18, p. 86, 90). The Micron data sheet
-- (N25Q064A, Rev. K 08/13):
--   p. 39 - 40 (Table 23, Figure 16): READ 03H, three address bytes MSB first on DQ0, taken at SCK's rising edges; the
--     data from the falling edge behind the last address bit, MSB first on DQ1, the address counting on through the
--     whole array; S# high ends the command at any time during the data
--   p. 18: SPI modes 0 and 3 (SCK low or high while S# is high); p. 61 - 62 (Figure 33, Table 30): after VCC,min no
--     command but READ STATUS REGISTER / READ FLAG STATUS REGISTER before tVTR = 150 us (polling allowed, WIP = 1)
--   p. 70 (Table 38): fR 54 MHz for READ, fC 108 MHz otherwise; tCH, tCL >= 4 ns; tSLCH, tCHSH, tSHCH >= 4 ns; tDVCH >=
--     2 ns, tCHDX >= 3 ns; tSHSL1 >= 20 ns behind a READ, tSHSL2 >= 50 ns behind any other command; tCLQV <= 7 ns
--     (30 pF), tCLQX >= 1 ns; tSHQZ <= 8 ns
-- Commands modelled: 03H READ, 05H READ STATUS REGISTER (WIP bit 0, WEL bit 1), on the Micron part 70H READ FLAG
-- STATUS REGISTER (bit 7: ready; the ISSI part has no 70H: a violation, as d550emu --d550x ignores it). With WR_EN (the flash path after boot, docs/system.md 7.4.2; hdl/boot/README.md 3) also 9FH READ
-- ID (Micron 20 BA 17, ISSI 9D 60 17), 06H WREN, 04H WRDI, 02H PAGE PROGRAM, D8H SECTOR ERASE (ISSI: BER64, 64 KiB)
-- and on the Micron part 50H CLEAR FLAG STATUS REGISTER (ISSI has no 50H: its Table 8.1, p. 23 - 24). Any other
-- command is a protocol violation (the address gate never lets S# fall for one: hdl/boot/README.md 3).
-- The write path (Micron p. 43 PROGRAM, p. 48 WRITE ENABLE / DISABLE, p. 50 SECTOR ERASE; ISSI 8.8 p. 40, 8.12 p. 45,
-- 8.14 / 8.15 p. 48 - 49, 6.1 p. 16): PP / SE need WEL (WREN beforehand; else a violation), start at S#'s rise behind
-- the whole command, then WIP = 1 for T_PP / T_SE and WEL = 0. PP's data wrap inside the page; a program ANDs.
-- **A PP / SE dropped**: S# high behind the command byte or behind a whole address byte, before the address is
-- complete (what the address gate does to a refused PP / SE): not executed, WEL stays 1 (Micron p. 43 / 50: "If S#
-- is not driven HIGH, the command is not executed, flag status register error bits are not set, and the write enable
-- latch remains set to 1"; ISSI p. 40 / 45: "otherwise the PP instruction will not be executed"); counted in ndrop,
-- no violation. S# high inside a bit-incomplete byte stays a violation. While WIP = 1 only 05H / 70H are allowed (ISSI
-- 8.1 p. 26: a READ is ignored; anything else here is a violation: the code must poll). T_PP / T_SE: the part's
-- maximum when left at 0 ns (Micron tPP 5 ms, tSE 3 s, p. 71 Table 38; ISSI tPP 0.8 ms, BER64 1.0 s, p. 91); a
-- bench scales them.
-- Every PP / SE is a step (steps; counted while count_en = 1). At step cut_at the operation is cut: it leaves a
-- residue (as model/nvsim/flash.c on backup/nvram-2026-12-09): a program 0 nothing, 1 a random part of the bits it
-- was taking to 0; an erase 0 unchanged, 1 erased, 2 some pages erased, 3 some pages 00H and the rest erased, 4 random
-- bytes, 5 erased except a few bits. Then the part is dead (cut_hit = 1, no output) until the bench ends. STEPLOG: one
-- line per step "k P addr n" / "k E addr".
-- dump (rising): the array BASE .. BASE + SIZE - 1 into the file DUMPF.
-- DQ1 is 'X' from tCLQX to tCLQV behind each falling SCK edge that moves it and 'Z' behind S#'s rise (tSHQZ).
-- Contents: the file IMG (raw bytes) from flash address BASE on; every other address reads FFH (an erased array).
-- Every violation is counted (viol) and the first MAXREP are reported (severity error). t = 0 is VCC,min.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use ieee.math_real.all;
use std.textio.all;

entity fcpu_flash is
  generic (
    IMG    : string  := "flash.bin";
    BASE   : natural := 0;
    SIZE   : natural := 16#800000#;                    -- the array (bytes read from IMG at most)
    TVTR   : time    := 300 us;                    -- the longer power-up: ISSI tVCE (Micron tVTR 150 us)
    MAXREP : natural := 10;
    WR_EN  : boolean := true;
    MICRON : boolean := false;                         -- the part (RDID, 50H, the default times)
    T_PP   : time    := 0 ns;
    T_SE   : time    := 0 ns;
    STEPLOG: string  := "";
    DUMPF  : string  := ""
  );
  port (
    cs_n   : in  std_logic;
    sck    : in  std_logic;
    mosi   : in  std_logic;                            -- DQ0
    miso   : out std_logic;                            -- DQ1
    viol   : out natural;                              -- protocol violations
    nread  : out natural;                              -- data bytes put out by READ
    nrd    : out natural;                              -- READ commands
    min_per: out time;                                 -- the shortest SCK period (rise to rise) during a READ
    count_en : in  std_logic := '1';
    pwr      : in  std_logic := '0';                   -- rising: a power-on (the part back after a cut)
    cut_at   : in  natural := 0;
    residue  : in  natural := 0;
    seed     : in  positive := 1;
    dump     : in  std_logic := '0';
    cut_hit  : out std_logic;
    steps    : out natural;
    ndrop    : out natural                             -- PP / SE dropped (S# high before the address is complete)
  );
end entity;

architecture sim of fcpu_flash is
  type mem_t is array (natural range <>) of natural range 0 to 255;
  type mem_p is access mem_t;
  constant TCLQV : time := 8 ns;                    -- ISSI tV at 30 pF (Micron tCLQV 7 ns)
  constant TCLQX : time := 1 ns;
  constant TSHQZ : time := 8 ns;
  function tpp return time is
  begin
    if T_PP /= 0 ns then return T_PP; elsif MICRON then return 5 ms; else return 800 us; end if;
  end function;
  function tse return time is
  begin
    if T_SE /= 0 ns then return T_SE; elsif MICRON then return 3 sec; else return 1 sec; end if;
  end function;
begin
  process
    type char_file is file of character;
    file f : char_file;
    variable fst : file_open_status;
    variable c : character;
    variable mem : mem_p := new mem_t'(0 to SIZE - 1 => 255);
    variable t_pwr : time := 0 ns;
    variable nmem : natural := 0;
    variable nv, nb, nr : natural := 0;
    variable bits, cmd : natural := 0;
    variable sr : std_logic_vector(7 downto 0);
    variable addr : natural := 0;
    variable phase : natural := 0;                     -- 0 command, 1 address, 2 data, 3 status out, 9 ignore
    variable obyte : natural := 0;
    variable obit : integer := -1;
    variable t_cs_fall, t_cs_rise, t_rise, t_fall, t_mosi : time := -1 sec;
    variable last_read : boolean := true;
    variable mp : time := 1 sec;
    variable sel : boolean := false;
    variable wel : boolean := false;
    variable wip_until : time := 0 ns;
    variable dead : boolean := false;
    variable nst, nd : natural := 0;
    variable pbuf : mem_t(0 to 255);
    variable pn : natural := 0;                        -- PP: data bytes taken
    variable s1, s2 : positive := 1;
    variable rr : real;
    variable seeded : boolean := false;
    variable ln : line;
    file slog : text;

    impure function rnd8 return natural is
    begin
      uniform(s1, s2, rr); return integer(trunc(rr * 256.0)) mod 256;
    end function;

    function hex6(a : natural) return string is
      constant H : string(1 to 16) := "0123456789ABCDEF";
      variable r : string(1 to 6);
      variable v : natural := a;
    begin
      for i in 6 downto 1 loop r(i) := H(v mod 16 + 1); v := v / 16; end loop;
      return r;
    end function;

    impure function wip return boolean is
    begin
      return now < wip_until;
    end function;

    procedure bad(s : string) is
    begin
      nv := nv + 1;
      viol <= nv;
      if nv <= MAXREP then report "n25q_model: " & s severity error; end if;
    end procedure;

    impure function rd(a : natural) return natural is
    begin
      if a >= BASE and a < BASE + nmem then return mem(a - BASE); else return 255; end if;
    end function;

    function band(a, b : natural) return natural is
    begin
      return to_integer(to_unsigned(a, 8) and to_unsigned(b, 8));
    end function;

    -- a step: PP (erase = false) at addr with pn bytes in pbuf, or SE of addr's sector
    procedure step(erase : boolean) is
      variable pg, a, sec, tk : natural;
    begin
      if count_en = '1' then
        nst := nst + 1; steps <= nst;
      end if;
      if STEPLOG'length > 0 and count_en = '1' then
        if erase then write(ln, integer'image(nst) & " E " & hex6(addr)); else write(ln, integer'image(nst) & " P " & hex6(addr) & " " & integer'image(pn)); end if;
        writeline(slog, ln); flush(slog);
      end if;
      if not seeded then s1 := seed; s2 := seed + 7919; seeded := true; end if;
      if addr < BASE or addr >= BASE + SIZE then
        bad("program / erase outside the modelled array at " & hex6(addr));
        return;
      end if;
      nmem := SIZE;                                    -- (the whole array is modelled once a write came)
      if count_en = '1' and nst = cut_at then
        dead := true; cut_hit <= '1';
        if not erase then
          pg := addr - addr mod 256;
          if residue = 1 then
            for i in 0 to pn - 1 loop
              a := pg + (addr + i) mod 256 - BASE;
              tk := band(mem(a), 255 - pbuf(i));       -- the bits this program takes to 0
              mem(a) := band(mem(a), 255 - band(tk, rnd8));
            end loop;
          elsif residue = 2 then                       -- done: all of it
            for i in 0 to pn - 1 loop
              a := pg + (addr + i) mod 256 - BASE;
              mem(a) := band(mem(a), pbuf(i));
            end loop;
          end if;
        else
          sec := addr - addr mod 65536 - BASE;
          case residue is
            when 1 => for i in 0 to 65535 loop mem(sec + i) := 255; end loop;
            when 2 => for p in 0 to 255 loop
                        if rnd8 mod 2 = 1 then for i in 0 to 255 loop mem(sec + p * 256 + i) := 255; end loop; end if;
                      end loop;
            when 3 => for p in 0 to 255 loop
                        tk := 255 * (rnd8 mod 2);
                        for i in 0 to 255 loop mem(sec + p * 256 + i) := tk; end loop;
                      end loop;
            when 4 => for i in 0 to 65535 loop mem(sec + i) := rnd8; end loop;
            when 5 => for i in 0 to 65535 loop mem(sec + i) := 255; end loop;
                      for k in 0 to 7 loop
                        a := sec + (rnd8 * 256 + rnd8) mod 65536;
                        mem(a) := band(mem(a), 255 - 2 ** (rnd8 mod 8));
                      end loop;
            when others => null;
          end case;
        end if;
        miso <= 'Z';
        return;
      end if;
      if erase then
        sec := addr - addr mod 65536 - BASE;
        for i in 0 to 65535 loop mem(sec + i) := 255; end loop;
        wip_until := now + tse;
      else
        pg := addr - addr mod 256;
        for i in 0 to pn - 1 loop
          a := pg + (addr + i) mod 256 - BASE;
          mem(a) := band(mem(a), pbuf(i));
        end loop;
        wip_until := now + tpp;
      end if;
      wel := false;
    end procedure;

    procedure dump_file is
      type dchar_file is file of character;
      file df : dchar_file;
    begin
      file_open(df, DUMPF, write_mode);
      for i in 0 to SIZE - 1 loop
        write(df, character'val(mem(i)));
      end loop;
      file_close(df);
    end procedure;
  begin
    viol <= 0; nread <= 0; nrd <= 0; min_per <= 1 sec; miso <= 'Z'; cut_hit <= '0'; steps <= 0; ndrop <= 0;
    if STEPLOG'length > 0 then file_open(slog, STEPLOG, write_mode); end if;
    file_open(fst, f, IMG, read_mode);
    if fst = open_ok then
      while not endfile(f) and nmem < SIZE loop
        read(f, c); mem(nmem) := character'pos(c); nmem := nmem + 1;
      end loop;
      file_close(f);
      nmem := SIZE;                                    -- (the rest of the array is erased)
    else
      report "n25q_model: no image " & IMG & ": an erased array" severity note;
    end if;
    loop
      wait on cs_n, sck, mosi, dump, pwr;
      if dump'event and dump = '1' and DUMPF'length > 0 then
        dump_file;
      end if;
      if pwr'event and pwr = '1' then                  -- a power-on: the part back, nothing running
        dead := false; cut_hit <= '0'; wip_until := 0 ns; wel := false; sel := false; phase := 9; t_pwr := now;
        t_cs_rise := -1 sec; t_rise := -1 sec; t_fall := -1 sec;
      end if;
      next when dead;
      -- S#
      if cs_n'event and cs_n = '0' then
        if t_cs_rise >= 0 sec then
          if last_read and now - t_cs_rise < 20 ns then bad("tSHSL1 < 20 ns"); end if;
          if not last_read and now - t_cs_rise < 50 ns then bad("tSHSL2 < 50 ns"); end if;
        end if;
        if t_rise >= 0 sec and now - t_rise < 4 ns then bad("tCHSL < 4 ns"); end if;
        sel := true; t_cs_fall := now; bits := 0; phase := 0; obit := -1;
      elsif cs_n'event and cs_n = '1' then
        if sel then
          if now - t_rise < 4 ns then bad("tCHSH < 4 ns"); end if;
          if phase = 0 and bits /= 0 then bad("S# high inside the command byte"); end if;
          if phase = 1 then
            if WR_EN and (cmd = 16#02# or cmd = 16#D8#) and bits mod 8 = 0 then
              nd := nd + 1; ndrop <= nd;               -- a PP / SE dropped: not executed, WEL unchanged
            else
              bad("S# high inside the address");
            end if;
          end if;
          if WR_EN then
            if phase = 4 then                          -- PP's data
              if bits /= 0 then bad("PP: S# high inside a data byte (not executed)");
              elsif pn = 0 then bad("PP without data");
              else step(false); end if;
            elsif phase = 5 then                       -- SE behind its address
              step(true);
            elsif phase = 6 then
              wel := true;
            elsif phase = 7 then
              wel := false;
            end if;
          end if;
          last_read := cmd = 16#03#;
        end if;
        sel := false; t_cs_rise := now; phase := 9;
        miso <= 'X' after TCLQX, 'Z' after TSHQZ;
      end if;
      -- MOSI: hold against the last rise
      if mosi'event then
        if sel and t_rise >= 0 sec and now - t_rise < 3 ns then bad("tCHDX < 3 ns"); end if;
        t_mosi := now;
      end if;
      -- SCK
      if sck'event and sck = '1' then
        if sel then
          if now - t_cs_fall < 4 ns then bad("tSLCH < 4 ns"); end if;
          if t_fall >= 0 sec and now - t_fall < 4 ns then bad("tCL < 4 ns"); end if;
          if now - t_mosi < 2 ns and phase < 2 then bad("tDVCH < 2 ns"); end if;
          if t_rise >= 0 sec and phase >= 2 and now - t_rise < mp then mp := now - t_rise; min_per <= mp; end if;
          if t_rise >= 0 sec and phase = 2 and now - t_rise < 20 ns then bad("SCK above 50 MHz in READ (ISSI NORD; Micron fR 54 MHz)"); end if;
          if t_rise >= 0 sec and now - t_rise < 9.259 ns then bad("SCK above fC = 108 MHz"); end if;
          if phase = 0 or phase = 1 then
            if mosi /= '0' and mosi /= '1' then bad("DQ0 not 0 / 1 at a rising SCK"); end if;
            sr := sr(6 downto 0) & mosi;
            bits := bits + 1;
            if phase = 0 and bits = 8 then
              cmd := to_integer(unsigned(sr)); bits := 0;
              if now - t_pwr < TVTR and cmd /= 16#05# and cmd /= 16#70# then
                bad("command " & integer'image(cmd) & " before tVTR (power-up)");
              end if;
              if wip and cmd /= 16#05# and cmd /= 16#70# then
                bad("command " & integer'image(cmd) & " while WIP = 1 (ignored by the part)");
                phase := 9;
              else
                case cmd is
                  when 16#03# => phase := 1; addr := 0; nr := nr + 1; nrd <= nr;
                  when 16#05# => phase := 3; obit := 8; obyte := 0;
                                 if wip then obyte := obyte + 1; end if;
                                 if wel then obyte := obyte + 2; end if;
                  when 16#70# => if MICRON then         -- ISSI has no 70H either (its Table 8.1, p. 23 - 24)
                                   phase := 3; obit := 8; obyte := 16#80#;
                                   if wip then obyte := 0; end if;
                                 else
                                   bad("unmodelled command 112 (70H: the ISSI part has none)"); phase := 9;
                                 end if;
                  when 16#9F# | 16#06# | 16#04# | 16#02# | 16#D8# | 16#50# =>
                    if not WR_EN or (cmd = 16#50# and not MICRON) then
                      bad("unmodelled command " & integer'image(cmd)); phase := 9;
                    else
                      case cmd is
                        when 16#9F# => phase := 8; obit := 8; addr := 0;
                                       if MICRON then obyte := 16#20#; else obyte := 16#9D#; end if;
                        when 16#06# => phase := 6;
                        when 16#04# => phase := 7;
                        when 16#50# => phase := 9;
                        when others => phase := 1; addr := 0; pn := 0;
                                       if not wel then bad("PP / SE without WREN"); end if;
                      end case;
                    end if;
                  when others => bad("unmodelled command " & integer'image(cmd)); phase := 9;
                end case;
              end if;
            elsif phase = 1 then
              addr := addr * 2;
              if mosi = '1' then addr := addr + 1; end if;
              if bits = 24 then
                addr := addr mod 16#800000#;
                if cmd = 16#02# then phase := 4; bits := 0;
                elsif cmd = 16#D8# then phase := 5;
                else phase := 2; obyte := rd(addr); obit := 8; end if;
              end if;
            end if;
          elsif phase = 4 then                         -- PP's data bytes
            if mosi /= '0' and mosi /= '1' then bad("DQ0 not 0 / 1 at a rising SCK"); end if;
            sr := sr(6 downto 0) & mosi;
            bits := bits + 1;
            if bits = 8 then
              bits := 0;
              pbuf(pn mod 256) := to_integer(unsigned(sr));
              if pn < 256 then pn := pn + 1; end if;
            end if;
          elsif phase = 5 or phase = 6 or phase = 7 then
            bad("clocks behind a command that takes none");
            phase := 9;
          end if;
        end if;
        t_rise := now;
      elsif sck'event and sck = '0' then
        if sel then
          if t_rise >= 0 sec and now - t_rise < 4 ns then bad("tCH < 4 ns"); end if;
          if (phase = 2 or phase = 3 or phase = 8) and obit >= 0 then
            if obit = 0 then                           -- the next byte
              if phase = 2 then
                nb := nb + 1; nread <= nb;
                addr := (addr + 1) mod 16#800000#; obyte := rd(addr);
              elsif phase = 8 then
                addr := addr + 1;
                if addr = 1 and MICRON then obyte := 16#BA#;
                elsif addr = 1 then obyte := 16#60#;
                elsif addr = 2 then obyte := 16#17#;
                else obyte := 0; end if;
              elsif cmd = 16#05# then                  -- the status again, as it is now
                obyte := 0;
                if wip then obyte := obyte + 1; end if;
                if wel then obyte := obyte + 2; end if;
              end if;
              obit := 8;
            end if;
            obit := obit - 1;
            if to_unsigned(obyte, 8)(obit) = '1' then
              miso <= 'X' after TCLQX, '1' after TCLQV;
            else
              miso <= 'X' after TCLQX, '0' after TCLQV;
            end if;
          end if;
        end if;
        t_fall := now;
      end if;
    end loop;
  end process;
end architecture;
