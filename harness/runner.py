"""One managed Strands invocation per host-owned session."""
from dataclasses import dataclass

from strands import Agent
from strands.context_manager import ContextManager
from strands.tools.executors import SequentialToolExecutor

from harness.inference import canonical
from harness.ollama_adapter import NativeModel
from harness.strands_workflow import ObservedStorage, WorkflowDispatcher, WorkflowRun


@dataclass(frozen=True)
class ManagedSession:
    """Keep the prompt, agent and authority together through finalization."""
    run: WorkflowRun
    dispatcher: WorkflowDispatcher
    _agent: Agent
    _prompt: str

    async def invoke(self):
        """Retire archive access on every exit, including task cancellation."""
        try:
            result = await self._agent.invoke_async(self._prompt)
            if self.run.failure:
                raise self.run.failure
            self.run.require(self.run.phase == "done", "agent stopped without terminal evidence")
            self.run.check_usage(result.invocation_context.usage)
            return result
        finally:
            self.run.retire()


def bind_channel(run, task, access_factory, channel):
    """Use the same registered tools and provider for mock trials and scheduled sessions."""
    return bind_session(run, task.prompt, task.tools, access_factory, NativeModel.bound(run, channel))


def bind_session(run, prompt, registry, access_factory, model):
    """Use the same Strands configuration for mock and scheduled sessions."""
    run.require(model.run is run, "model belongs to another run")
    run.require(prompt == run.prompt, "prompt drift")
    dispatcher = WorkflowDispatcher(run, registry, access_factory(run))
    manager = ContextManager(archive={"storage": ObservedStorage(run)})
    agent = Agent(model=model, system_prompt=run.system,
                  tools=dispatcher.tools(), hooks=[dispatcher], callback_handler=None,
                  retry_strategy=None, context_manager=manager, background_tasks=False,
                  memory_manager=None, load_tools_from_directory=False,
                  tool_executor=SequentialToolExecutor())
    registered = agent.tool_registry.get_all_tool_specs()
    run.require(canonical(registered) == canonical(run.framework_specs), "SDK tool drift")
    return ManagedSession(run, dispatcher, agent, prompt)
