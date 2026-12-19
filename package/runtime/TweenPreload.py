"""Attach active Tween queues to the native phases of their owning World."""

from contextlib import nullcontext
from infernux.lifecycle import InxPreload
from infernux.timing import Time


class _TweenSchedule:
    def __init__(self, driver, add_update, *, world_id=None, reload_owner=None):
        from infernux_tween import UpdateType
        from infernux.lib._Infernux import _tween_float32

        self._driver = driver
        self._world_id = world_id
        self._reload_owner = reload_owner
        self._closed = False
        self._active = active = {phase: False for phase in (UpdateType.NORMAL, UpdateType.LATE, UpdateType.FIXED)}
        self._registrations = registrations = {}
        manager = driver.manager
        frame_unscaled = 0.0

        def normal(delta):
            nonlocal frame_unscaled
            frame_unscaled = Time.unscaled_delta_time
            if manager.use_smooth_delta_time:
                delta = Time.smooth_delta_time
                frame_unscaled = min(frame_unscaled, _tween_float32(manager.max_smooth_unscaled_time))
            if active[UpdateType.NORMAL]:
                manager._dispatch(delta, frame_unscaled, UpdateType.NORMAL, schedule=self)

        def late(delta):
            if manager.use_smooth_delta_time:
                delta = Time.smooth_delta_time
            manager._dispatch(delta, frame_unscaled, UpdateType.LATE, schedule=self)

        def fixed(delta):
            scale = Time.time_scale
            if scale > 0:
                if manager.use_smooth_delta_time:
                    delta = Time.smooth_delta_time
                manager._dispatch(delta, _tween_float32(delta / scale), UpdateType.FIXED, schedule=self)

        for phase, tick in ((UpdateType.NORMAL, normal), (UpdateType.LATE, late), (UpdateType.FIXED, fixed)):
            registrations[phase] = add_update(tick, phase=phase.engine_phase, enabled=False)

    def set_active(self, phase, enabled):
        from infernux_tween import UpdateType

        if self._closed or phase == UpdateType.MANUAL:
            return
        active = self._active
        active[phase] = enabled
        if phase in (UpdateType.NORMAL, UpdateType.LATE):
            # Late uses this World's Normal-phase unscaled sample.
            self._registrations[UpdateType.NORMAL].enabled = active[UpdateType.NORMAL] or active[UpdateType.LATE]
        if phase != UpdateType.NORMAL:
            self._registrations[phase].enabled = enabled

    def cancel(self):
        """Retire this World's callbacks and roots while it still owns its objects."""
        from infernux.lib import _Infernux

        self._closed = True
        for registration in self._registrations.values():
            registration.close()
        if self._reload_owner is not None:
            self._reload_owner.close()
        try:
            with _Infernux._RuntimeWorldScope(self._world_id):
                self._driver.manager._clear_schedule(self)
        finally:
            self._driver.worlds.pop(self._world_id, None)


class _TweenRuntime:
    def __init__(self, manager, context):
        self.manager = manager
        self.worlds = {}
        self.world_runtime = None
        self.reload_owner = None
        # Engines with a single simulation table keep using the preload's table.
        if hasattr(getattr(context, "engine", None), "_world_runtimes"):
            from infernux.engine.reload.owners import current_owner
            from infernux.engine.runtime_worlds import current_world_runtime

            self.world_runtime = current_world_runtime
            self.reload_owner = current_owner()
        self.author = _TweenSchedule(self, context.add_update)

    def current_schedule(self, *, create=False):
        world = self.world_runtime() if self.world_runtime is not None else None
        if world is None:
            return self.author
        schedule = self.worlds.get(world.identity)
        if create:
            if world.scope._closed:
                raise ReferenceError("Cannot create a tween in a retired World")
            if schedule is None:
                from infernux.execution import component_execution
                from infernux.runtime_services import register_update

                # Registrations share the World lifetime but are admitted by
                # the preload's source, even if a component creates the first root.
                owner = self.reload_owner.child() if self.reload_owner is not None else None
                with component_execution(None), (owner.enter() if owner is not None else nullcontext()):
                    schedule = _TweenSchedule(self, register_update, world_id=world.identity, reload_owner=owner)
                self.worlds[world.identity] = schedule
                world.scope._resources.add(schedule)
        return schedule

    def close(self):
        for schedule in tuple(self.worlds.values()):
            schedule.cancel()
        self.manager.clear()
        self.manager._runtime_driver = None


class TweenPreload(InxPreload):
    def preload(self, context):
        context.own_python_library("runtime/infernux_tween")
        from infernux_tween import _default_manager

        driver = _TweenRuntime(_default_manager, context)
        _default_manager._runtime_driver = driver
        context.add_cleanup(driver.close)
