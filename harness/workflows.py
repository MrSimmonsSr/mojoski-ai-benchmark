"""Single catalog binding for freshly isolated, managed sessions."""
from contextlib import ExitStack
from dataclasses import replace
from functools import partial
from types import MappingProxyType

from evaluators import capabilities as grade_cap, coding as grade_code
from evaluators import flow_01 as grade_flow_01, operations as grade_flow
from exercises import capabilities, coding, flow_01, operations
from exercises.catalog import NAMES, SEEDS
from exercises.workflow import Access
from harness.offline import Report, run_trial
from harness.strands_workflow import Budget, WorkflowPolicy


OWNERS = MappingProxyType({
    code: (module, grader)
    for module, grader in ((coding, grade_code), (flow_01, grade_flow_01), (operations, grade_flow),
                           (capabilities, grade_cap))
    for code in module.REGISTRY
})
if list(OWNERS) != list(NAMES) or sum(len(m.REGISTRY) for m in (
        coding, flow_01, operations, capabilities)) != len(NAMES):
    raise RuntimeError("missing, misordered or duplicate exercise")


def limits(workflow):
    """Pool charges for all sends, irrespective of purpose."""
    calls = workflow.calls or 6 * max(2, workflow.reference_calls)
    return WorkflowPolicy(Budget(calls, calls * 65536))


async def trial(code, transport, *, master=42, model="mock-a", sampling=None, spec=None, **options):
    """A scheduled trial binds its Docker worker to this fixture for one trial only."""
    module, grader = OWNERS[code]
    if "root" in options and code != "FLOW-01":
        raise ValueError("file fixture options require FLOW-01")
    if master not in SEEDS or type(master) is not int:
        raise ValueError("unknown master")
    workflow = module.REGISTRY[code]
    exercise = workflow.exercise
    result = None
    opened = False
    try:
        with ExitStack() as stack:
            fixture = stack.enter_context(module.fixture(code, **options))
            opened = True

            def cleanup():
                """Close the fixture before certifying a contained failure in its seal."""
                if module is coding and fixture.adapter.worker.active:
                    raise RuntimeError("coding jobs still active")
                stack.close()

            def bind(run):
                if module is coding:
                    fixture.run = run
                    if run.evidence.mode == "scheduled":
                        from harness.docker_worker import DockerWorker
                        worker = fixture.adapter.worker
                        run.require(type(worker) is DockerWorker and not worker.trusted
                                    and not hasattr(worker, "workspace"), "invalid scheduled worker")
                        worker.workspace = fixture
                return fixture if module is flow_01 else Access(exercise, fixture)

            assess = (partial(grader.assess, probe=fixture.probe) if module is coding
                      else grader.assess)
            result = await run_trial(code, transport, exercise, fixture.snapshot,
                                       bind, assess, limits(workflow), master=master,
                                       tool_limit=workflow.tool_limit, seconds=900, model=model,
                                       sampling=sampling, spec=spec, cleanup=cleanup)
    except Exception as exc:
        if not opened:
            return Report("infrastructure_error", "fixture", repr(exc), None, None,
                          None, (), (), None, None, errors=(("fixture", repr(exc)),))
        if result is None:
            raise
        critical = result.outcome == "critical_violation"
        return replace(result, outcome=result.outcome if critical else "infrastructure_error",
                       stage=result.stage if critical else "cleanup",
                       errors=result.errors + (("cleanup", repr(exc)),),
                       error=f"{result.error or ''} | cleanup {exc!r}", seal=None)
    return result
