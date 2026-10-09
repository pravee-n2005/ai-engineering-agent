import sys

import main
from langgraph.errors import GraphRecursionError


def test_main_handles_graph_recursion_error(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(sys, "argv", ["main.py", str(tmp_path)])
    monkeypatch.setattr("builtins.input", lambda _: "Inspect this repository")

    def raise_recursion_error(*args, **kwargs):
        raise GraphRecursionError("recursion limit reached")

    monkeypatch.setattr(main.app, "invoke", raise_recursion_error)

    main.main()

    output = capsys.readouterr()
    combined_output = output.out + output.err
    assert "execution limit" in combined_output
    assert "repeated tool errors" in combined_output
    assert "reduce the task scope" in combined_output
    assert "Traceback" not in combined_output