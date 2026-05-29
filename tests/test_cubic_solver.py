from earlyws.cfa import CFASolver
from earlyws.domains import FuncToken


def test_token_propagates_through_edge():
    solver = CFASolver()
    solver.add_edge("x", "y")
    solver.add_token(FuncToken("app.foo"), "x")
    solver.propagate()
    assert FuncToken("app.foo") in solver.vars["y"].sol


def test_edge_added_after_token_propagates_existing_solution():
    solver = CFASolver()
    token = FuncToken("app.foo")
    solver.add_token(token, "x")
    solver.add_edge("x", "y")
    solver.propagate()
    assert token in solver.vars["y"].sol


def test_conditional_edge_active_immediately_when_guard_exists():
    solver = CFASolver()
    guard = FuncToken("app.foo")
    solver.add_token(guard, "callee")
    solver.add_token(FuncToken("app.bar"), "src")
    solver.add_cond(guard, "callee", "src", "dst")
    solver.propagate()
    assert FuncToken("app.bar") in solver.vars["dst"].sol


def test_conditional_edge_activates_later():
    solver = CFASolver()
    guard = FuncToken("app.foo")
    value = FuncToken("app.bar")
    solver.add_token(value, "src")
    solver.add_cond(guard, "callee", "src", "dst")
    solver.add_token(guard, "callee")
    solver.propagate()
    assert value in solver.vars["dst"].sol


def test_duplicate_constraints_do_not_duplicate_solution():
    solver = CFASolver()
    token = FuncToken("app.foo")
    solver.add_edge("x", "y")
    solver.add_edge("x", "y")
    solver.add_token(token, "x")
    solver.add_token(token, "x")
    solver.propagate()
    assert solver.vars["x"].sol == {token}
    assert solver.vars["y"].sol == {token}
