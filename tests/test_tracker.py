"""The tracking rules against sequences modelled on a real Bambu Lab A1 (Home Assistant history, Nov/Dec 2026)."""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from print_calendar import stats
from print_calendar.snapshots import Value, replay
from print_calendar.tracker import FAILED, FINISHED, RUNNING, UNKNOWN, Print, Snapshot, Tracker

UTC = timezone.utc
VIENNA = ZoneInfo("Europe/Vienna")


def t(hhmmss: str, day: int = 7) -> datetime:
    h, m, s = (int(x) for x in hhmmss.split(":"))
    return datetime(2026, 12, day, h, m, s, tzinfo=UTC)


def snap(at, status, **kw) -> Snapshot:
    return Snapshot(at=at, status=status, **kw)


def run(*snaps) -> Tracker:
    tracker = Tracker()
    for s in snaps:
        tracker.update(s)
    return tracker


def test_normal_print_with_stale_values_during_prepare():
    # prepare still shows the previous print's 100 % and a start time rounded to the minute
    tr = run(
        snap(t("06:23:21"), "prepare", name="Tag-Ringe", start=t("06:23:00"), progress=100, layer=599, weight_g=0),
        snap(t("06:23:30"), "prepare", name="Tag-Ringe", start=t("06:23:17"), progress=100, weight_g=16.52,
             length_m=4.97),
        snap(t("06:23:44"), "running", name="Tag-Ringe", start=t("06:23:17"), progress=0, layer=0, layers=49,
             expected_end=t("07:15:00")),
        snap(t("06:50:00"), "running", start=t("06:23:17"), progress=55, layer=27, weight_g=16.51),
        snap(t("07:17:10"), "finish", start=t("06:23:17"), progress=100, layer=49),
    )
    [p] = tr.prints
    assert (p.start, p.end, p.result) == (t("06:23:17"), t("07:17:10"), FINISHED)
    assert (p.weight_g, p.used_g(), p.layer, p.layers, p.length_m) == (16.51, 16.51, 49, 49, 4.97)
    assert tr.current is None


def test_aborted_print_counts_filament_by_progress_even_if_progress_resets():
    tr = run(
        snap(t("07:24:00"), "running", name="HEAD-Ringe", start=t("07:23:34"), progress=48, weight_g=6.16),
        snap(t("07:37:56"), "failed", start=t("07:23:34"), progress=49),
        snap(t("07:37:57"), "failed", start=t("07:23:34"), progress=0),  # reset right after the abort
    )
    [p] = tr.prints
    assert (p.result, p.progress, p.used_g(), p.end) == (FAILED, 49, 3.02, t("07:37:56"))


def test_gap_that_hides_an_end_and_the_next_start():
    # 04.12.: the printer drops off at 74 %, comes back an hour later running a different print
    tr = run(
        snap(t("16:57:15", 4), "running", name="SSHkeys", start=t("16:27:21", 4), progress=74, weight_g=8.99),
        snap(t("16:59:32", 4), "unavailable"),
        snap(t("18:02:33", 4), "running", name="Kranz", start=t("17:22:15", 4), progress=12, weight_g=213.87),
    )
    first, second = tr.prints
    assert (first.result, first.end, first.used_g()) == (UNKNOWN, t("16:57:15", 4), 6.65)
    assert (second.name, second.result, second.start) == ("Kranz", RUNNING, t("17:22:15", 4))


def test_unavailable_and_offline_keep_the_print_open():
    tr = run(
        snap(t("08:20:00"), "running", start=t("08:19:00"), progress=10),
        snap(t("10:51:00"), "offline"),
        snap(t("10:51:05"), "unavailable", start=None),
        snap(t("10:51:30"), "running", start=t("08:19:00"), progress=60),
    )
    [p] = tr.prints
    assert (p.result, p.progress) == (RUNNING, 60)


def test_idle_while_open_closes_as_unknown_at_last_seen():
    tr = run(
        snap(t("08:20:00"), "running", start=t("08:19:00"), progress=10),
        snap(t("09:00:00"), "idle"),
    )
    [p] = tr.prints
    assert (p.result, p.end) == (UNKNOWN, t("08:20:00"))


def test_end_seen_without_the_run_uses_the_expected_end_and_is_not_duplicated():
    # after a restart the printer reports "finish" with the last print's data
    finished = snap(t("06:15:00"), "finish", name="plate_13", start=t("00:38:14"), expected_end=t("02:13:00"),
                    weight_g=41.34, progress=100)
    tr = run(finished, snap(t("18:32:00"), "finish", name="plate_13", start=t("00:38:14"), weight_g=41.34))
    [p] = tr.prints
    assert (p.result, p.start, p.end, p.used_g()) == (FINISHED, t("00:38:14"), t("02:13:00"), 41.34)


def test_stale_finish_long_after_the_end_is_ignored():
    tr = run(snap(t("12:00:00", 10), "finish", start=t("00:38:14", 7), expected_end=t("02:13:00", 7)))
    assert tr.prints == []


def test_unknown_print_is_completed_by_a_later_finish():
    tr = run(
        snap(t("16:57:15", 4), "running", start=t("16:27:21", 4), progress=74, weight_g=8.99),
        snap(t("17:30:00", 4), "idle"),
        snap(t("17:31:00", 4), "finish", start=t("16:27:21", 4), expected_end=t("17:05:00", 4)),
    )
    [p] = tr.prints
    assert (p.result, p.end, p.used_g()) == (FINISHED, t("17:05:00", 4), 8.99)


def test_closed_print_is_not_reopened_by_a_stale_active_state():
    tr = run(
        snap(t("06:23:44"), "running", start=t("06:23:17"), progress=5),
        snap(t("07:17:10"), "finish", start=t("06:23:17")),
        snap(t("07:20:00"), "prepare", start=t("06:23:17")),  # new job, start time not yet updated
    )
    [p] = tr.prints
    assert p.result == FINISHED


def test_replay_takes_one_snapshot_per_burst():
    def v(state):
        return Value(state, {})

    changes = [
        (t("18:02:33"), "print_status", v("running")),  # written before the new start time
        (t("18:02:33") + timedelta(milliseconds=40), "start_time", v("2026-12-04T17:22:15+00:00")),
        (t("18:02:33") + timedelta(milliseconds=80), "print_weight", v("213.87")),
        (t("18:05:00"), "print_progress", v("13")),
    ]
    snaps = replay(changes)
    assert len(snaps) == 2
    assert (snaps[0].status, snaps[0].start, snaps[0].weight_g) == ("running", datetime(2026, 12, 4, 17, 22, 15, tzinfo=UTC), 213.87)
    assert snaps[1].progress == 13 and snaps[1].weight_g == 213.87


def test_replay_reads_objects_and_ignores_unknown_values():
    snaps = replay([
        (t("10:00:00"), "printable_objects", Value("2", {"objects": {"1": "Deckel", "2": "Ring"}})),
        (t("10:00:00"), "start_time", Value("unknown", {})),
        (t("10:00:00"), "print_weight", Value("unavailable", {})),
    ])
    assert (snaps[0].objects, snaps[0].start, snaps[0].weight_g) == (("Deckel", "Ring"), None, None)


def test_month_figures_and_texts():
    now = t("12:00:00", 11)
    prints = [
        Print(start=datetime(2026, 11, 30, 23, 30, tzinfo=UTC), last_seen=now, end=datetime(2026, 12, 1, 1, 0, tzinfo=UTC),
              result=FINISHED, weight_g=10, progress=100),  # 01.12. 00:30 in Vienna -> December
        Print(start=t("08:00:00", 5), last_seen=now, end=t("09:30:00", 5), result=FAILED, weight_g=58.8, progress=12,
              layers=200, layer=24, name="Reisig-Ring"),
        Print(start=t("11:00:00", 11), last_seen=now, result=RUNNING, weight_g=20, progress=50,
              expected_end=t("13:00:00", 11)),
        Print(start=datetime(2026, 11, 20, 10, tzinfo=UTC), last_seen=now, end=datetime(2026, 11, 20, 11, tzinfo=UTC),
              result=FINISHED, weight_g=5),
    ]
    dec = stats.figures(prints, "2026-12", VIENNA, now)
    assert (dec.prints, dec.finished, dec.failed, dec.running) == (3, 1, 1, 1)
    assert dec.hours == 4.0  # 1.5 + 1.5 + 1 (running, up to now)
    assert dec.filament_g == round(10 + 58.8 * 0.12 + 20 * 0.5, 1)
    assert stats.figures(prints, "2026-11", VIENNA, now).prints == 1
    assert stats.title(prints[1]) == "✗ Reisig-Ring"
    assert stats.title(prints[2]) == "▶ 3D-Druck · 50 %"
    assert stats.description(prints[1], now) == (
        "Ergebnis: abgebrochen bei 12 %\nDauer: 1:30 h\nFilament: ca. 7,1 g von 58,8 g\nSchichten: 24 von 200"
    )
    assert prints[2].finish_time(now) == t("13:00:00", 11)
    assert prints[2].finish_time(t("14:00:00", 11)) == t("14:00:00", 11)  # overdue: ends now, not in the past


def test_total_filament_only_grows_while_a_print_runs():
    tr = Tracker()
    totals = []
    for at, status, progress in [("10:00:00", "running", 10), ("10:30:00", "running", 60), ("11:00:00", "finish", 99)]:
        tr.update(snap(t(at), status, start=t("09:59:00"), progress=progress, weight_g=20))
        totals.append(stats.total_filament_g(tr.prints))
    assert totals == sorted(totals) and totals[-1] == 20


def test_print_survives_storage_roundtrip():
    p = Print(start=t("06:23:17"), last_seen=t("07:17:10"), name="x", end=t("07:17:10"), result=FINISHED,
              weight_g=1.5, objects=["a"])
    assert Print.from_dict(p.to_dict()) == p
