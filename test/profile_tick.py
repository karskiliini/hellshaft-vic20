#!/usr/bin/env python3
"""Cycle profile of busy game ticks (development tool, not part of the test suite).

Starts a two player game on level LEVEL with random walking and shooting, then stops the emulator at every label of
interest during N ticks and reads VIA 2 timer 2 (started at the sync line by the main loop) - the cycles between two
consecutive stops are charged to the label of the first stop. Prints the sum per label, per tick average and worst tick.
Usage: profile_tick.py [ticks] [level] [model]"""
import os, random, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_tests as rt

TICKS = int(sys.argv[1]) if len(sys.argv) > 1 else 150
LEVEL = int(sys.argv[2]) if len(sys.argv) > 2 else 4
MODEL = sys.argv[3] if len(sys.argv) > 3 else "vic20pal"
LABELS = ["render_frame", "collect", "su_draw", "su_remove", "composite", "comp_av", "comp_h", "comp_sh", "store_state", "vacate", "overlay",
          "write_cells", "tm_read", "read_inputs", "update_players", "update_shots", "update_enemies",
          "collide", "check_progress", "draw_hud", "snd_tick", "tick_probe", "fig_move", "dec_creature", "add_score",
          "kill_creature", "fire_shot", "try_spawn", "spitter_fire", "comp_fv", "set_ptrs", "near_fig", "dec_player_cell", "dec_player_mid"]

sim = rt.Sim(model=MODEL, seconds=900)
try:
    sim.start_game(p1=True, p2=True)
    sim.w("rng", 0x5a)                       # (deterministic runs, so that two builds can be compared)
    sim.w("level", LEVEL)
    sim.w("e_left", 12)
    sim.w("e_spawn", 12)
    for i in range(2):
        sim.w("p_lives", 3, i)
    rnd = random.Random(5)
    keys = [0, 0]
    prof_labels = {}
    for n in LABELS:
        prof_labels[sim.lab[n]] = n
    warm = 400
    ticks = []
    for k in range(warm + TICKS):
        if k == warm:
            for a in prof_labels:
                sim.vm.checkpoint(a)
        if k % 12 == 0:
            keys = [rnd.choice(rt.STICKS) | (rt.IN_FIRE if rnd.random() < 0.2 else 0) for _ in range(2)]
            sim.joy(keys[0])
            sim.kb2(keys[1])
        for i in range(2):
            if sim.b("p_lives", i) < 2:
                sim.w("p_lives", 3, i)
        if k < warm:
            sim.tick()
            continue
        # profiled tick: resume until the main loop stop again, record every label stop
        ev = []
        sim.vm.resume()
        while True:
            pc = sim.vm.wait_stop(40)
            if pc is None:
                raise rt.Fail("no stop")
            if pc == sim.ml_go:
                break
            tm = sim.vm.mem(0x9128, 0x9129, resume=False)
            ev.append((prof_labels.get(pc, "?%04x" % pc), 0xffff - (tm[0] + 256 * tm[1])))
            sim.vm.resume()
        sim.running = False
        sim.snap_cache = None
        ticks.append((ev, sum(sim.bs("d_on", 14)), sim.b("tick_late")))
    # aggregate
    tot = {}
    cnt = {}
    worst = None
    totals = []
    for ev, nobj, late in ticks:
        end = ev[-1][1] if ev else 0
        totals.append((end, nobj))
        for (a, ta), (b, tb) in zip(ev, ev[1:]):
            tot[a] = tot.get(a, 0) + (tb - ta)
        for a, ta in ev:
            cnt[a] = cnt.get(a, 0) + 1
    n = len(ticks)
    print("profile of %d ticks, level %d, %s; per tick average (cycles charged to the label until the next stop), calls per tick:" % (n, LEVEL, MODEL))
    for a in sorted(tot, key=lambda x: -tot[x]):
        print("  %-18s %8.0f   calls %5.1f" % (a, tot[a] / n, cnt[a] / n))
    ends = sorted(v[0] for v in totals)
    worst = sorted(ticks, key=lambda v: -(v[0][-1][1] if v[0] else 0))[:3]
    for ev, nobj, late in worst:
        agg = {}
        for (a, ta), (b, tb) in zip(ev, ev[1:]):
            agg[a] = agg.get(a, 0) + (tb - ta)
        print("worst tick %d cycles, %d objects: %s" % (ev[-1][1], nobj, ", ".join("%s %d" % (k, v) for k, v in sorted(agg.items(), key=lambda kv: -kv[1])[:9])))
    ev0 = worst[0][0]
    print("sequence:", " ".join("%s@%d" % (a, tt) for a, tt in ev0))
    print("mean tick %d" % (sum(v[0] for v in totals) / n))
    print("last event time (about the whole tick without the sound): median %d, 95%% %d, max %d; objects drawn avg %.1f" % (
        ends[n // 2], ends[n * 95 // 100], ends[-1], sum(v[1] for v in totals) / n))
finally:
    sim.close()
