-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- memtest: the HyperRAM board test's sequencer (hdl/hyperram/README.md 4). It drives the unit `hyperram` through
-- its three client ports as the clone will (the CPU's byte port with d550_bus's rules: one request a clock, a write
-- never followed by the next write within 70 clocks, a read waiting for its answer; the LA32's request pairs two
-- clocks apart; the writer's word reads one at a time) and reports one text line per phase over the UART:
--   INIT  ID0, CR0 as read back, the controller's err flag
--   FILL  every byte of the 8 MiB written by CPU byte writes: pat(address, pass)
--   NV    every word read by the writer's port, both bytes checked
--   PCM   the LA32's 1 MiB read as request pairs: neighbours (one two-word read each) and pairs that are not
--   CPU   every 7th byte read by the CPU's port
--   MASK  64 KiB: the odd bytes rewritten (inverted), even bytes must stay (the write mask)
--   MIX   2^20 clocks: PCM pairs every 96 clocks, CPU write / read-back pairs, writer reads, all at once; the
--         largest request-to-answer times and the PCM deadline misses (word 1 > 74 clocks, word 2 > 73)
--   WALK  walking ones / zeros in a byte; one marker at every address bit (aliasing of an address line)
--   PASS  the pass number and OK / FAIL; then the next pass with another pattern. A received byte restarts at INIT.
-- Numbers in hexadecimal. ok = '1' after a pass without any error since the (re)start.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity memtest is
  generic (FILL_BYTES : natural := 2**23; NV_WORDS : natural := 2**22; PCM_WORDS : natural := 2**19;
           MIX_CLOCKS : natural := 2**20;
           -- the regions (byte addresses; a simulation shrinks them into its smaller FILL)
           MASK_BASE  : natural := 16#200000#; MASK_LEN : natural := 16#10000#;
           MIXN_BASE  : natural := 16#500000#; MIXN_LEN : natural := 16#200000#;
           MIXC_BASE  : natural := 16#400000#; MIXC_LEN : natural := 16#8000#);
  port (
    clk, rst  : in  std_logic;
    restart   : in  std_logic;
    ready     : in  std_logic;
    err_in    : in  std_logic;
    id0, cr0  : in  std_logic_vector(15 downto 0);
    pcm_req   : out std_logic;
    pcm_addr  : out unsigned(18 downto 0);
    pcm_valid : in  std_logic;
    pcm_data  : in  std_logic_vector(15 downto 0);
    hy_req    : out std_logic;
    hy_we     : out std_logic;
    hy_addr   : out unsigned(22 downto 0);
    hy_wdata  : out std_logic_vector(7 downto 0);
    hy_valid  : in  std_logic;
    hy_rdata  : in  std_logic_vector(7 downto 0);
    nv_req    : out std_logic;
    nv_addr   : out unsigned(21 downto 0);
    nv_valid  : in  std_logic;
    nv_rdata  : in  std_logic_vector(15 downto 0);
    -- the line printer
    tx_load   : out std_logic;
    tx_data   : out std_logic_vector(7 downto 0);
    tx_busy   : in  std_logic;
    ok        : out std_logic
  );
end entity;

architecture rtl of memtest is
  subtype byte is std_logic_vector(7 downto 0);
  type line_t is array (0 to 63) of byte;

  function pat(a : unsigned(22 downto 0); s : unsigned(7 downto 0)) return byte is
    variable v : unsigned(7 downto 0);
  begin
    v := a(7 downto 0) xor a(15 downto 8) xor ('0' & a(22 downto 16)) xor s;
    return std_logic_vector(v(6 downto 0) & v(7));            -- rotated: no byte equal to its address byte
  end function;

  type st_t is (S_IDLE, S_INIT, S_FILL, S_NV, S_PCM, S_CPU, S_MASKW, S_MASKR, S_WALKW, S_WALKR, S_MIX, S_MIXEND,
                S_PASS, S_PRINT);
  signal st, nxt : st_t := S_IDLE;
  signal pass : unsigned(15 downto 0) := (others => '0');
  signal seed : unsigned(7 downto 0) := x"5A";
  signal a    : unsigned(23 downto 0) := (others => '0');   -- the phase's counter
  signal gap  : natural range 0 to 127 := 0;
  signal wt   : std_logic := '0';                             -- an answer awaited
  signal errs, terr : unsigned(31 downto 0) := (others => '0');
  signal f_a  : unsigned(23 downto 0) := (others => '0');
  signal f_e, f_g : std_logic_vector(15 downto 0) := (others => '0');
  signal ln   : line_t := (others => x"00");
  signal li   : natural range 0 to 64 := 0;
  signal okq  : std_logic := '0';
  -- PCM
  signal pw   : unsigned(18 downto 0) := (others => '0');
  signal pw2  : unsigned(18 downto 0) := (others => '0');
  signal pn   : natural range 0 to 3 := 0;                    -- answers awaited
  signal pc   : unsigned(7 downto 0) := (others => '0');      -- clocks since the first request
  signal pmax1, pmax2, cmax, nmax : unsigned(7 downto 0) := (others => '0');
  signal miss : unsigned(15 downto 0) := (others => '0');
  -- MIX
  signal lfsr : unsigned(22 downto 0) := (0 => '1', others => '0');
  signal slot : natural range 0 to 95 := 0;
  signal cph  : natural range 0 to 3 := 0;
  signal cgap : natural range 0 to 127 := 0;
  signal cwa  : unsigned(22 downto 0) := (others => '0');
  signal cwd  : byte := x"00";
  signal cc, nc : unsigned(7 downto 0) := (others => '0');
  signal nwa  : unsigned(21 downto 0) := (others => '0');
  signal nwt  : std_logic := '0';

  constant PMASK : unsigned(18 downto 0) := to_unsigned(PCM_WORDS - 1, 19);

  function hexc(n : std_logic_vector(3 downto 0)) return byte is
  begin
    if unsigned(n) < 10 then return std_logic_vector(x"30" + unsigned(n)); end if;
    return std_logic_vector(x"37" + unsigned(n));
  end function;
begin
  ok <= okq;

  process (clk)
    variable v  : line_t;
    variable p  : natural range 0 to 64;
    variable e  : byte;
    variable w  : std_logic_vector(15 downto 0);
    variable ad : unsigned(22 downto 0);
    variable pa : unsigned(18 downto 0);

    procedure put(s : string) is
    begin
      for i in s'range loop
        if p < 62 then v(p) := std_logic_vector(to_unsigned(character'pos(s(i)), 8)); p := p + 1; end if;
      end loop;
    end procedure;
    procedure puth(x : std_logic_vector) is
      variable y : std_logic_vector(x'length - 1 downto 0) := x;
    begin
      for i in x'length / 4 - 1 downto 0 loop
        if p < 62 then v(p) := hexc(y(4 * i + 3 downto 4 * i)); p := p + 1; end if;
      end loop;
    end procedure;
    procedure say(next_st : st_t) is
    begin
      v(p) := x"0D"; v(p + 1) := x"0A"; v(p + 2) := x"00";
      ln <= v; li <= 0; nxt <= next_st; st <= S_PRINT;
    end procedure;
    procedure begin_line is
    begin
      v := (others => x"00"); p := 0;
    end procedure;
    procedure result(name : string; next_st : st_t) is
    begin
      begin_line; put(name); put(" ERR="); puth(std_logic_vector(errs));
      if errs /= 0 then put(" AT="); puth(std_logic_vector(f_a)); put(" EXP="); puth(f_e); put(" GOT="); puth(f_g); end if;
      say(next_st);
    end procedure;
    procedure bad(x : unsigned(23 downto 0); ex, got : std_logic_vector(15 downto 0)) is
    begin
      if errs = 0 then f_a <= x; f_e <= ex; f_g <= got; end if;
      errs <= errs + 1; terr <= terr + 1;
    end procedure;
  begin
    if rising_edge(clk) then
      hy_req <= '0'; nv_req <= '0'; pcm_req <= '0'; tx_load <= '0';
      lfsr <= lfsr(21 downto 0) & (lfsr(22) xor lfsr(17));    -- x^23 + x^18 + 1
      case st is
        when S_IDLE =>
          if ready = '1' then st <= S_INIT; end if;
        when S_INIT =>
          begin_line; put("HYPERRAM TEST INIT ID0="); puth(id0); put(" CR0="); puth(cr0); put(" ERR=");
          put((1 => character'val(48 + to_integer(unsigned'('0' & err_in)))));
          a <= (others => '0'); errs <= (others => '0'); gap <= 0;
          say(S_FILL);
        -- ---- every byte, CPU byte writes ----
        when S_FILL =>
          if gap /= 0 then
            gap <= gap - 1;
          elsif a = FILL_BYTES then
            begin_line; put("FILL "); puth(std_logic_vector(a)); put(" BYTES"); a <= (others => '0'); wt <= '0';
            say(S_NV);
          else
            ad := a(22 downto 0);
            hy_req <= '1'; hy_we <= '1'; hy_addr <= ad; hy_wdata <= pat(ad, seed);
            a <= a + 1; gap <= 20;
          end if;
        -- ---- every word, the writer's port ----
        when S_NV =>
          if wt = '0' then
            if a = NV_WORDS then
              result("NV ", S_PCM); a <= (others => '0'); errs <= (others => '0'); pn <= 0;
              pmax1 <= (others => '0'); pmax2 <= (others => '0'); miss <= (others => '0');
            else
              nv_req <= '1'; nv_addr <= a(21 downto 0); wt <= '1';
            end if;
          elsif nv_valid = '1' then
            ad := a(21 downto 0) & '0';
            w := pat(ad + 1, seed) & pat(ad, seed);
            if nv_rdata /= w then bad(a, w, nv_rdata); end if;
            a <= a + 1; wt <= '0';
          end if;
        -- ---- the LA32's 1 MiB as request pairs: neighbours, then a stride ----
        when S_PCM =>
          if pn = 0 then
            if a = PCM_WORDS / 2 + PCM_WORDS / 64 then
              begin_line; put("PCM ERR="); puth(std_logic_vector(errs)); put(" MISS="); puth(std_logic_vector(miss));
              put(" MAX1="); puth(std_logic_vector(pmax1)); put(" MAX2="); puth(std_logic_vector(pmax2));
              if errs /= 0 then put(" AT="); puth(std_logic_vector(f_a)); put(" EXP="); puth(f_e); put(" GOT="); puth(f_g); end if;
              a <= (others => '0'); errs <= (others => '0'); wt <= '0';
              say(S_CPU);
            else
              if a < PCM_WORDS / 2 then
                pw <= a(17 downto 0) & '0'; pw2 <= (a(17 downto 0) & '0') + 1;
              else
                pw <= (a(12 downto 0) & "000000") and PMASK;
                pw2 <= ((a(12 downto 0) & "000000") + 16#1235#) and PMASK;
              end if;
              pn <= 3; pc <= (others => '0');
            end if;
          else
            pc <= pc + 1;
            if pn = 3 then
              if pc = 0 then pcm_req <= '1'; pcm_addr <= pw; end if;
              if pc = 2 then pcm_req <= '1'; pcm_addr <= pw2; pn <= 2; end if;
            elsif pcm_valid = '1' then
              pa := pw when pn = 2 else pw2;
              ad := "000" & pa & '0';
              w := pat(ad + 1, seed) & pat(ad, seed);
              if pcm_data /= w then bad("00000" & pa, w, pcm_data); end if;
              if pn = 2 then                                  -- (request 1 was high while pc = 1, request 2 at 3)
                if pc - 1 > pmax1 then pmax1 <= pc - 1; end if;
                if pc - 1 > 74 then miss <= miss + 1; end if;
                pn <= 1;
              else
                if pc - 3 > pmax2 then pmax2 <= pc - 3; end if;
                if pc - 3 > 73 then miss <= miss + 1; end if;
                pn <= 0; a <= a + 1;
              end if;
            elsif pc = 255 then
              bad("00000" & pw, x"0000", x"FFFF"); pn <= 0; a <= a + 1;
            end if;
          end if;
        -- ---- every 7th byte, the CPU's port ----
        when S_CPU =>
          if wt = '0' then
            if a >= FILL_BYTES then
              result("CPU", S_MASKW); a <= to_unsigned(MASK_BASE, 24); errs <= (others => '0'); gap <= 0;
            else
              hy_req <= '1'; hy_we <= '0'; hy_addr <= a(22 downto 0); wt <= '1';
            end if;
          elsif hy_valid = '1' then
            e := pat(a(22 downto 0), seed);
            if hy_rdata /= e then bad(a, x"00" & e, x"00" & hy_rdata); end if;
            a <= a + 7; wt <= '0';
          end if;
        -- ---- the write mask: the odd bytes of 64 KiB rewritten inverted ----
        when S_MASKW =>
          if gap /= 0 then
            gap <= gap - 1;
          elsif a = MASK_BASE + MASK_LEN then
            a <= to_unsigned(MASK_BASE / 2, 24); wt <= '0';            -- its words
            st <= S_MASKR;
          else
            ad := a(22 downto 1) & '1';
            hy_req <= '1'; hy_we <= '1'; hy_addr <= ad; hy_wdata <= not pat(ad, seed);
            a <= a + 2; gap <= 20;
          end if;
        when S_MASKR =>
          if wt = '0' then
            if a = (MASK_BASE + MASK_LEN) / 2 then
              result("MASK", S_MIX); a <= (others => '0'); errs <= (others => '0');
              pmax1 <= (others => '0'); pmax2 <= (others => '0'); cmax <= (others => '0'); nmax <= (others => '0');
              miss <= (others => '0'); pn <= 0; cph <= 0; cgap <= 0; nwt <= '0'; slot <= 0;
            else
              nv_req <= '1'; nv_addr <= a(21 downto 0); wt <= '1';
            end if;
          elsif nv_valid = '1' then
            ad := a(21 downto 0) & '0';
            w := (not pat(ad + 1, seed)) & pat(ad, seed);
            if nv_rdata /= w then bad(a, w, nv_rdata); end if;
            a <= a + 1; wt <= '0';
          end if;
        -- ---- walking bits: 0 - 15 data (ones, zeros) at 300000 +; 16 - 39 address bits (byte 2^k, and 0) ----
        when S_WALKW =>
          if gap /= 0 then
            gap <= gap - 1;
          elsif a = 40 then
            a <= (others => '0'); wt <= '0'; st <= S_WALKR;
          else
            hy_req <= '1'; hy_we <= '1'; gap <= 20; a <= a + 1;
            if a < 8 then
              hy_addr <= to_unsigned(16#300000#, 23) + a(22 downto 0); hy_wdata <= std_logic_vector(shift_left(unsigned'(x"01"), to_integer(a(2 downto 0))));
            elsif a < 16 then
              hy_addr <= to_unsigned(16#300000#, 23) + a(22 downto 0); hy_wdata <= not std_logic_vector(shift_left(unsigned'(x"01"), to_integer(a(2 downto 0))));
            elsif a = 16 then
              hy_addr <= (others => '0'); hy_wdata <= x"A5";
            else
              hy_addr <= shift_left(to_unsigned(1, 23), to_integer(a) - 17); hy_wdata <= std_logic_vector(a(7 downto 0));
            end if;
          end if;
        when S_WALKR =>
          if wt = '0' then
            if a = 40 then
              result("WALK", S_PASS);
            else
              hy_req <= '1'; hy_we <= '0'; wt <= '1';
              if a < 16 then hy_addr <= to_unsigned(16#300000#, 23) + a(22 downto 0);
              elsif a = 16 then hy_addr <= (others => '0');
              else hy_addr <= shift_left(to_unsigned(1, 23), to_integer(a) - 17); end if;
            end if;
          elsif hy_valid = '1' then
            if a < 8 then e := std_logic_vector(shift_left(unsigned'(x"01"), to_integer(a(2 downto 0))));
            elsif a < 16 then e := not std_logic_vector(shift_left(unsigned'(x"01"), to_integer(a(2 downto 0))));
            elsif a = 16 then e := x"A5";
            else e := std_logic_vector(a(7 downto 0)); end if;
            if hy_rdata /= e then bad(a, x"00" & e, x"00" & hy_rdata); end if;
            a <= a + 1; wt <= '0';
          end if;
        -- ---- all three at once ----
        when S_MIX =>
          a <= a + 1;
          -- the LA32: a pair at slot clocks 6 / 8, word 1 by +74, word 2 by +73
          slot <= 0 when slot = 95 else slot + 1;
          if slot = 6 and pn = 0 then
            pcm_req <= '1'; pcm_addr <= lfsr(18 downto 0) and PMASK; pw <= lfsr(18 downto 0) and PMASK;
            pw2 <= ((lfsr(18 downto 0) + 1) and PMASK) when lfsr(20) = '1' else
                   ((lfsr(18 downto 0) xor "1000000000000000101") and PMASK);
            pn <= 3; pc <= (others => '0');
          elsif pn /= 0 then
            pc <= pc + 1;
            if pn = 3 and pc = 1 then pcm_req <= '1'; pcm_addr <= pw2; pn <= 2; end if;
            if pcm_valid = '1' then
              pa := pw when pn = 2 else pw2;
              ad := "000" & pa & '0';
              w := pat(ad + 1, seed) & pat(ad, seed);
              if pcm_data /= w then bad("00000" & pa, w, pcm_data); end if;
              if pn = 2 then                                  -- (request 1 was high while pc = 0, request 2 at 2)
                if pc > pmax1 then pmax1 <= pc; end if;
                if pc > 74 then miss <= miss + 1; end if;
                pn <= 1;
              else
                if pc - 2 > pmax2 then pmax2 <= pc - 2; end if;
                if pc - 2 > 73 then miss <= miss + 1; end if;
                pn <= 0;
              end if;
            elsif pc = 200 then
              miss <= miss + 1; pn <= 0;
            end if;
          end if;
          -- the CPU: a write to 400000 + x, at least 70 clocks later a read of it, at least 70 clocks later the next
          cc <= cc + 1;
          if cgap /= 0 then
            cgap <= cgap - 1;
          elsif cph = 0 then
            ad := to_unsigned(MIXC_BASE, 23) + (lfsr and to_unsigned(MIXC_LEN - 1, 23));
            cwa <= ad; cwd <= std_logic_vector(lfsr(22 downto 15));
            hy_req <= '1'; hy_we <= '1'; hy_addr <= ad;
            hy_wdata <= std_logic_vector(lfsr(22 downto 15));
            cph <= 1; cgap <= 70;
          elsif cph = 1 then
            hy_req <= '1'; hy_we <= '0'; hy_addr <= cwa; cph <= 2; cc <= (others => '0');
          elsif hy_valid = '1' then
            if hy_rdata /= cwd then bad('0' & cwa, x"00" & cwd, x"00" & hy_rdata); end if;
            if cc > cmax then cmax <= cc; end if;
            cph <= 0; cgap <= 70;
          end if;
          -- the writer: word reads of the pattern where nothing else writes
          nc <= nc + 1;
          if nwt = '0' then
            nv_req <= '1'; nv_addr <= to_unsigned(MIXN_BASE / 2, 22) + (lfsr(21 downto 0) and to_unsigned(MIXN_LEN / 2 - 1, 22));
            nwa <= to_unsigned(MIXN_BASE / 2, 22) + (lfsr(21 downto 0) and to_unsigned(MIXN_LEN / 2 - 1, 22)); nwt <= '1';
            nc <= (others => '0');
          elsif nv_valid = '1' then
            ad := nwa & '0';
            w := pat(ad + 1, seed) & pat(ad, seed);
            if nv_rdata /= w then bad("00" & nwa, w, nv_rdata); end if;
            if nc > nmax then nmax <= nc; end if;
            nwt <= '0';
          end if;
          if a = MIX_CLOCKS then st <= S_MIXEND; gap <= 0; end if;
        when S_MIXEND =>
          -- the answers in flight come and are not checked; then the line
          if gap /= 127 then gap <= gap + 1; end if;
          if gap = 127 then
            begin_line; put("MIX ERR="); puth(std_logic_vector(errs)); put(" MISS="); puth(std_logic_vector(miss));
            put(" PCM1="); puth(std_logic_vector(pmax1)); put(" PCM2="); puth(std_logic_vector(pmax2));
            put(" CPU="); puth(std_logic_vector(cmax)); put(" NV="); puth(std_logic_vector(nmax));
            if errs /= 0 then put(" AT="); puth(std_logic_vector(f_a)); end if;
            a <= (others => '0'); errs <= (others => '0'); gap <= 0;
            say(S_WALKW);
          end if;
        when S_PASS =>
          begin_line; put("PASS "); puth(std_logic_vector(pass));
          if terr = 0 and err_in = '0' then put(" OK"); okq <= '1'; else put(" FAIL ERRORS="); puth(std_logic_vector(terr)); okq <= '0'; end if;
          pass <= pass + 1; seed <= seed + x"35"; a <= (others => '0'); errs <= (others => '0'); gap <= 0;
          say(S_FILL);
        -- ---- the line printer ----
        when S_PRINT =>
          if tx_busy = '0' and tx_load = '0' then
            if ln(li) = x"00" or li = 63 then
              st <= nxt;
            else
              tx_load <= '1'; tx_data <= ln(li); li <= li + 1;
            end if;
          end if;
      end case;
      if restart = '1' then
        st <= S_IDLE; terr <= (others => '0'); okq <= '0'; pass <= (others => '0'); seed <= x"5A";
      end if;
      if rst = '1' then
        st <= S_IDLE; terr <= (others => '0'); okq <= '0'; pass <= (others => '0'); seed <= x"5A";
      end if;
    end if;
  end process;
end architecture;
