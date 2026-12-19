-- Copyright (C) 2026 Sascha Ittner
-- SPDX-License-Identifier: GPL-3.0-or-later
-- vhla_synth_pkg: the core's view for the joined test benches (vhla_synth_core's and stage1_core's port dbg). Synthesis
-- leaves the port open (no logic of its own: every field is a wire of the core). The bench needs no VHDL-2008 external names
-- and runs on ghdl-gcc.
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

package vhla_synth_pkg is
  type core_dbg_t is record
    reset_n  : std_logic;                    -- the CPU's /RESET
    bus_a    : unsigned(15 downto 0);
    bus_as, bus_we, bus_rd, bus_wr : std_logic;
    bus_din  : std_logic_vector(7 downto 0); -- what the core takes
    bus_wait : std_logic;                    -- as the CPU sees it
    state_ce : std_logic;
    hy_req, hy_we, hy_valid : std_logic;     -- the CPU's HyperRAM client port (d550_bus's side)
    hy_addr  : unsigned(22 downto 0);
    hy_wdata : std_logic_vector(7 downto 0);
    pcm_req, pcm_valid : std_logic;
    int2_n   : std_logic;                    -- the gate array's INT2 (before the CPU's pin)
    p2_2     : std_logic;                    -- the CPU's P2.2 pin as wired
    ea_n     : std_logic;                    -- the CPU's /EA as wired
    ready, boot, ok : std_logic;
    pc       : unsigned(15 downto 0);        -- the CPU's program counter (the fetch watch)
    b_status : std_logic_vector(3 downto 0); -- the boot ROM's state (FC06 bits 7-4)
    b_settings : std_logic_vector(7 downto 0); -- FC09, FC0A as the flash CPU sets them
    b_card   : std_logic_vector(1 downto 0);
    mrom_we  : std_logic;                    -- the flash CPU's writes: the mask ROM's second port, mem_eprom's port B
                                             -- (wdata: port B's byte)
    mrom_wa  : unsigned(12 downto 0);
    eprom_we : std_logic;
    eprom_a  : unsigned(15 downto 0);
    wdata    : std_logic_vector(7 downto 0);
  end record;
  -- vhla_synth_core's flash CPU side for the joined bench (hdl/vhla_synth/tb/tb_s5join.vhd): wires only, the
  -- port left open in vhla_synth_top
  type vhla_synth_fcmon_t is record
    hold, failure : std_logic;                  -- the flash CPU's hold output (before the /RESET logic), the failure state
    led_p0   : std_logic;                       -- the MIDI LED's port term (P0.2 where it is an output) before the blink
    mrom_we, mrom_h : std_logic;                -- the mask ROM's second port: its write and its H
    mrom_wa, mrom_ra : unsigned(12 downto 0);  -- the write address, the flash CPU's read address
    mrom_wd  : std_logic_vector(7 downto 0);
    ep_we    : std_logic;                       -- mem_eprom's port B write (as mem_eprom sees it)
    ep_a     : unsigned(15 downto 0);
    ep_d     : std_logic_vector(7 downto 0);
    nv_req, nv_we, nv_ack : std_logic;          -- the HyperRAM's third port
  end record;
end package;
