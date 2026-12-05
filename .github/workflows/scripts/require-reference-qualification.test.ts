import assert from "node:assert/strict";
import test from "node:test";

import { requireReferenceQualification } from "./require-reference-qualification.ts";

const sha = "a".repeat(40);

function fixture(runs: { id: number; head_sha: string; event: string; conclusion: string | null }[]) {
  const calls: Record<string, unknown>[] = [];
  const outputs: Record<string, string> = {};
  const github = {
    rest: {
      actions: {
        async listWorkflowRuns(parameters: Record<string, unknown>) {
          calls.push(parameters);
          return { data: { workflow_runs: runs } };
        },
      },
    },
  };
  const core = {
    info() {},
    setOutput(name: string, value: string) {
      outputs[name] = value;
    },
  };
  const context = { repo: { owner: "owner", repo: "python-build" } };
  return { calls, outputs, github, core, context };
}

test("selects the newest successful dispatch run for the commit", async () => {
  const { calls, outputs, github, core, context } = fixture([
    { id: 7, head_sha: sha, event: "workflow_dispatch", conclusion: "success" },
    { id: 9, head_sha: sha, event: "workflow_dispatch", conclusion: "success" },
    { id: 12, head_sha: "b".repeat(40), event: "workflow_dispatch", conclusion: "success" },
    { id: 13, head_sha: sha, event: "workflow_dispatch", conclusion: "failure" },
  ]);
  const id = await requireReferenceQualification({
    github,
    context,
    core,
    workflow: "reference-qualification.yml",
    sha,
  });
  assert.equal(id, 9);
  assert.equal(outputs.run_id, "9");
  assert.equal(calls.length, 1);
  assert.equal(calls[0].workflow_id, "reference-qualification.yml");
  assert.equal(calls[0].head_sha, sha);
  assert.equal(calls[0].status, "success");
  assert.equal(calls[0].event, "workflow_dispatch");
});

test("rejects a commit with no successful reference run", async () => {
  const { outputs, github, core, context } = fixture([
    { id: 12, head_sha: "b".repeat(40), event: "workflow_dispatch", conclusion: "success" },
    { id: 13, head_sha: sha, event: "workflow_dispatch", conclusion: "failure" },
  ]);
  await assert.rejects(
    requireReferenceQualification({
      github,
      context,
      core,
      workflow: "reference-qualification.yml",
      sha,
    }),
    /No successful reference-qualification\.yml run/,
  );
  assert.deepEqual(outputs, {});
});
