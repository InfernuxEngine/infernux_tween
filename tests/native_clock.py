"""Exercise the engine-owned frame filter with real fixed steps and a Play restart."""
import math
from contextlib import contextmanager
from pathlib import Path
import sys

from infernux.components.value_ownership import value_world
from infernux.lib import Infernux, RuntimeMode, SceneManager, native_dir
from infernux.resources import resources_path
from infernux.timing import Time


@contextmanager
def play_session(manager):
    identity = manager._begin_runtime_world()
    try:
        with value_world(identity):
            manager.set_active_scene(manager.create_scene("Clock"))
            assert manager._publish_runtime_world(identity)
            manager.play()
            try:
                yield
            finally:
                manager.stop()
    finally:
        manager._begin_runtime_world_retirement(identity)
        assert manager._retire_runtime_world_scenes(identity)
        assert manager._finish_runtime_world_retirement(identity)


def check_clock(engine, manager):
    with play_session(manager):
        assert Time.smooth_delta_time == 0
        engine.tick(.02)
        assert Time.smooth_delta_time == 0
        engine.tick(.01)
        assert math.isclose(Time.smooth_delta_time, .01, abs_tol=1e-8)
        fixed_before = manager.fixed_step_index
        engine.tick(.1)
        # Multiple physics steps must contribute just one frame sample.
        assert manager.fixed_step_index > fixed_before + 1
        engine.tick(.02)
        assert math.isclose(Time.smooth_delta_time, .05555556, abs_tol=2e-8)
        for _ in range(128):
            engine.tick(.02)
        assert math.isclose(Time.smooth_delta_time, .02, abs_tol=1e-8)
        Time.time_scale = 0
        engine.tick(.5)
        assert Time.delta_time == 0 and 0 < Time.smooth_delta_time < .02
        Time.time_scale = 1
    with play_session(manager):
        assert Time.smooth_delta_time == 0
        engine.tick(.001)
        assert Time.smooth_delta_time == 0


if __name__ == "__main__":
    project = Path(sys.argv[1])
    (project / "ProjectSettings").mkdir()
    engine = Infernux(native_dir, RuntimeMode.Headless)
    try:
        engine.init_headless(str(project), resources_path)
        check_clock(engine, SceneManager.instance())
    finally:
        engine.cleanup()
