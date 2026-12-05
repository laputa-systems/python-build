interface WorkflowRun {
  id: number;
  head_sha: string;
  event: string;
  conclusion: string | null;
}

interface Github {
  rest: {
    actions: {
      listWorkflowRuns(parameters: {
        owner: string;
        repo: string;
        workflow_id: string;
        head_sha: string;
        status: "success";
        event: "workflow_dispatch";
        per_page: number;
      }): Promise<{ data: { workflow_runs: WorkflowRun[] } }>;
    };
  };
}

interface Core {
  info(message: string): void;
  setOutput(name: string, value: string): void;
}

interface Context {
  repo: { owner: string; repo: string };
}

export async function requireReferenceQualification({
  github,
  context,
  core,
  workflow,
  sha,
}: {
  github: Github;
  context: Context;
  core: Core;
  workflow: string;
  sha: string;
}): Promise<number> {
  const { data } = await github.rest.actions.listWorkflowRuns({
    owner: context.repo.owner,
    repo: context.repo.repo,
    workflow_id: workflow,
    head_sha: sha,
    status: "success",
    event: "workflow_dispatch",
    per_page: 100,
  });
  const runs = data.workflow_runs
    .filter((run) => run.head_sha === sha && run.conclusion === "success")
    .sort((left, right) => right.id - left.id);
  if (runs.length === 0) {
    throw new Error(
      `No successful ${workflow} run for ${sha}: dispatch it on this commit before releasing`,
    );
  }
  const [latest] = runs;
  core.info(`Using ${workflow} run ${latest.id} for ${sha}`);
  core.setOutput("run_id", String(latest.id));
  return latest.id;
}
