defmodule SymphonyElixir.Beads.Adapter do
  @moduledoc "Local Beads tracker. Only the host claims and hands back work."
  @behaviour SymphonyElixir.Tracker
  alias SymphonyElixir.Tracker.Issue

  @impl true
  def validate_config(_) do
    if File.dir?(Path.join(System.get_env("BEADS_PROJECT", ""), ".beads")) and
         File.regular?(System.get_env("BEADS_HELPER", "")),
       do: :ok,
       else: {:error, :invalid_beads_project}
  end

  @impl true
  def secret_environment_names(_),
    do: ["BEADS_PROJECT", "BEADS_HELPER", "BEADS_DIR", "BEADS_DOLT_PASSWORD"]

  @impl true
  def fetch_issues_by_states(states), do: read("candidates", states)
  @impl true
  def fetch_issues_by_ids(ids), do: read("refresh", ids)

  defp read(_, []), do: {:ok, []}

  defp read(op, args) do
    with {:ok, rows} when is_list(rows) <- call(op, args) do
      {:ok, Enum.map(rows, &issue/1)}
    end
  end

  defp issue(row) do
    %Issue{
      id: row["id"],
      identifier: row["id"],
      title: row["title"],
      state: row["status"],
      description: row["description"],
      labels: row["labels"] || [],
      priority: row["priority"] + 1,
      assignee_id: row["assignee"],
      blocked_by: Enum.map(row["blocked_by"], &%{id: &1["id"], identifier: &1["id"], state: &1["status"]}),
      dispatchable: row["eligible"],
      created_at: date(row["created_at"]),
      updated_at: date(row["updated_at"])
    }
  end

  defp date(value) do
    case DateTime.from_iso8601(value) do
      {:ok, dt, _} -> dt
      _ -> nil
    end
  end

  defp call(op, args) do
    case System.cmd("python3", [System.fetch_env!("BEADS_HELPER"), op | args], stderr_to_stdout: true) do
      {json, 0} -> Jason.decode(json)
      {message, _} -> {:error, {:beads_cli, String.slice(message, 0, 512)}}
    end
  end

  @impl true
  def agent_tool_specs do
    [
      %{
        "name" => "beads_submit_for_review",
        "description" => "Run Chrome verification and return the current issue for review. Supply browser steps ending with a visible assertion. Ticket-authored browser-steps take precedence.",
        "inputSchema" => %{
          "type" => "object",
          "required" => ["summary"],
          "additionalProperties" => false,
          "properties" => %{
            "summary" => %{"type" => "string", "maxLength" => 2000},
            "steps" => %{
              "type" => "array",
              "items" => %{
                "type" => "object",
                "required" => ["action"],
                "additionalProperties" => false,
                "properties" => %{
                  "action" => %{
                    "type" => "string",
                    "enum" => ~w(fill click select reload text value count)
                  },
                  "selector" => %{"type" => "string"},
                  "value" => %{"type" => "string"}
                }
              }
            }
          }
        }
      }
    ]
  end

  @impl true
  def execute_agent_tool("beads_submit_for_review", %{"summary" => summary} = args, opts)
      when is_binary(summary) do
    case call("review", [
           Keyword.fetch!(opts, :issue).id,
           summary,
           Jason.encode!(Map.get(args, "steps", []))
         ]) do
      {:ok, result} -> reply(true, Jason.encode!(result))
      {:error, reason} -> reply(false, inspect(reason))
    end
  end

  def execute_agent_tool(_, _, _), do: reply(false, "Invalid Beads tool call")

  defp reply(ok, text),
    do: %{
      "success" => ok,
      "output" => text,
      "contentItems" => [%{"type" => "inputText", "text" => text}]
    }
end
