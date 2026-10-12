from datetime import timedelta

from apscheduler.triggers.interval import IntervalTrigger

from homefeed_worker.scheduler import POLL_CHECK_MINUTES, build_scheduler, poll_subscriptions


def test_build_scheduler_registers_the_subscription_poll() -> None:
    scheduler = build_scheduler()

    [job] = scheduler.get_jobs()
    assert job.id == "poll_subscriptions"
    assert job.func is poll_subscriptions
    assert isinstance(job.trigger, IntervalTrigger)
    assert job.trigger.interval == timedelta(minutes=POLL_CHECK_MINUTES)
    assert job.max_instances == 1
    assert job.coalesce is True
    assert not scheduler.running


def test_poll_job_runs_the_given_function() -> None:
    calls: list[str] = []
    scheduler = build_scheduler(poll=lambda: calls.append("poll"))

    [job] = scheduler.get_jobs()
    job.func()

    assert calls == ["poll"]
