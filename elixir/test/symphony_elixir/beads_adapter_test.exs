defmodule SymphonyElixir.BeadsAdapterTest do
  use ExUnit.Case, async: false

  alias SymphonyElixir.Beads.Adapter
  alias SymphonyElixir.{Tracker, Workflow}

  @moduletag :tmp_dir

  setup %{tmp_dir: dir} do
    helper = Path.join(dir, "bridge.py")
    saved = Map.new(~w(BEADS_PROJECT BEADS_HELPER), &{&1, System.get_env(&1)})

    on_exit(fn ->
      Enum.each(saved, fn
        {key, nil} -> System.delete_env(key)
        {key, value} -> System.put_env(key, value)
      end)
    end)

    System.put_env(%{"BEADS_PROJECT" => dir, "BEADS_HELPER" => helper})
    File.mkdir!(Path.join(dir, ".beads"))

    File.write!(helper, """
    import json, sys
    from pathlib import Path
    op, *args = sys.argv[1:]
    if op == "review":
        if args[1] == "reject":
            sys.exit("verification failed")
        print(json.dumps({"id": args[0], "steps": json.loads(args[2])}))
    else:
        print(Path(__file__).with_name("rows.json").read_text())
    """)

    :ok
  end

  test "selects the Beads adapter and isolates the store from the agent" do
    assert {:ok, Adapter} = Tracker.adapter_for_kind("beads")
    assert :ok = Adapter.validate_config(%{})
    assert "BEADS_DIR" in Adapter.secret_environment_names(%{})
    System.delete_env("BEADS_HELPER")
    assert {:error, :invalid_beads_project} = Adapter.validate_config(%{})
  end

  test "maps discovered and refreshed issues, including Beads priority zero", %{tmp_dir: dir} do
    File.write!(
      Path.join(dir, "rows.json"),
      Jason.encode!([
        %{
          id: "demo-2",
          title: "Import",
          status: "open",
          priority: 0,
          eligible: false,
          blocked_by: [%{id: "demo-1", status: "open"}],
          created_at: "2026-01-01T00:00:00Z",
          updated_at: "unknown"
        }
      ])
    )

    assert {:ok, []} = Adapter.fetch_issues_by_ids([])
    assert {:ok, [issue]} = Adapter.fetch_issues_by_states(["open"])
    assert {:ok, [^issue]} = Adapter.fetch_issues_by_ids(["demo-2"])
    assert issue.identifier == "demo-2"
    assert issue.priority == 1
    refute issue.dispatchable
    assert [%{id: "demo-1", state: "open"}] = issue.blocked_by
    assert %DateTime{} = issue.created_at
    assert is_nil(issue.updated_at)
  end

  test "binds evidence submission to the current issue and reports verification failures" do
    assert [%{"name" => tool}] = Adapter.agent_tool_specs()
    opts = [issue: %{id: "demo-2"}]
    steps = [%{"action" => "text", "selector" => "h1", "value" => "排班"}]
    result = Adapter.execute_agent_tool(tool, %{"summary" => "ready", "steps" => steps}, opts)
    assert result["success"]
    assert Jason.decode!(result["output"]) == %{"id" => "demo-2", "steps" => steps}
    refute Adapter.execute_agent_tool(tool, %{"summary" => "reject"}, opts)["success"]
    refute Adapter.execute_agent_tool("unknown", %{}, opts)["success"]
  end

  test "workflow splitting preserves the UTF-8 continuation bytes in 导入", %{tmp_dir: dir} do
    path = Path.join(dir, "WORKFLOW.md")
    File.write!(path, "---\ntracker: {}\n---\n导入名册。\n")
    assert {:ok, %{prompt: "导入名册。"}} = Workflow.load(path)
  end
end
