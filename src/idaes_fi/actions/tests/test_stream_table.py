"""
Tests for stream table action
"""

import json

import pytest
from pyomo.environ import ConcreteModel
from pyomo.network import Arc

from .. import stream_table as ST
from idaes_fi import FlowsheetRunner


@pytest.fixture
def runner():
    return FlowsheetRunner(steps=[], report_db=False)


@pytest.mark.unit
def test_smoke(runner):
    # should fail with no runner obj
    with pytest.raises(Exception):
        obj = ST.StreamTable(runner=None)
    # should fail with wrong runner obj
    with pytest.raises(Exception):
        obj = ST.StreamTable(runner="runner")
    # should succeed with correct runner obj
    obj = ST.StreamTable(runner=runner)


@pytest.mark.unit
def test_report_empty(runner):
    obj = ST.StreamTable(runner=runner)
    report = obj.report()
    assert report.index == []
    assert report.units == []
    assert report.columns == []
    assert report.data == []
    assert report.endpoints == {}


@pytest.mark.unit
def test_model_without_streams(runner):
    runner.model = ConcreteModel()
    table = ST.StreamTable(runner)
    table.after_run()
    assert table.report().endpoints == {}


@pytest.mark.unit
def test_report_without_endpoints():
    legacy = {
        "columns": ["fs.feed"],
        "index": ["pressure"],
        "units": ["Pa"],
        "data": [[[0.0, "fixed"]]],
    }
    report = ST.StreamTable.Report.model_validate_json(json.dumps(legacy))
    assert report.endpoints == {}
    assert report.model_dump(mode="json", exclude={"endpoints"}) == legacy


@pytest.mark.unit
def test_report_none_data(runner):
    # set up a stream table with some None values in the data
    obj = ST.StreamTable(runner=runner)
    obj._stream_table = {
        "columns": ["stream1", "stream2", "stream3"],
        "index": ["var1", "var2"],
        "units": ["unit1", "unit2"],
        # different variations of None in data
        "data": [
            ["unit", (1.0, "fixed"), (2.0, "free"), ("-", None)],
            ["unit", (1.0, "fixed"), (None, "free"), (3.0, None)],
        ],
    }

    # will fail if we don't first convert data
    with pytest.raises(ValueError):
        report = obj.report()

    # should succeed after converting data
    print(f"stream tableraw data: {obj._stream_table['data']}")
    obj._stream_table["data"] = obj._convert_data(obj._stream_table["data"])
    print(f"stream table converted data: {obj._stream_table['data']}")
    report = obj.report()


@pytest.fixture
def demo_table(runner):
    from idaes_fi.tests.demo_flowsheet import build_flowsheet

    runner.model = build_flowsheet()
    return ST.StreamTable(runner)


@pytest.mark.component
def test_full_stream_names(runner, demo_table):
    """Column names and both port paths survive JSON serialization."""
    demo_table.after_run()
    saved = json.loads(demo_table.report().model_dump_json())
    assert set(saved["endpoints"]) == set(saved["columns"])
    for arc in runner.model.component_data_objects(Arc, descend_into=True):
        assert arc.name in saved["columns"]
        assert saved["endpoints"][arc.name] == {
            "source": arc.source.name,
            "destination": arc.destination.name,
        }


@pytest.mark.component
def test_indexed_stream_endpoints(runner, demo_table):
    fs = runner.model.fs
    streams = {0: fs.s01, 1: fs.s02}

    def rule(block, i):
        return {"source": streams[i].source, "destination": streams[i].destination}

    fs.links = Arc(list(streams), rule=rule)
    demo_table.after_run()
    report = demo_table.report()
    for i, arc in streams.items():
        column = f"fs.links[{i}]"
        assert column in report.columns
        assert report.endpoints[column].source == arc.source.name
        assert report.endpoints[column].destination == arc.destination.name


@pytest.mark.component
@pytest.mark.parametrize("failure", ["missing", "unreadable"])
def test_endpoint_failure_preserves_values(runner, demo_table, monkeypatch, failure):
    """Losing one port must leave all readings and the other stream intact."""
    demo_table.after_run()
    expected = json.loads(demo_table.report().model_dump_json())
    first = runner.model.fs.s01
    del expected["endpoints"][first.name]
    source = type(first).source

    def read_source(arc):
        if arc is not first:
            return source.__get__(arc, type(arc))
        if failure == "unreadable":
            raise RuntimeError("Cannot read source port")
        return None

    monkeypatch.setattr(type(first), "source", property(read_source))
    demo_table.after_run()
    assert json.loads(demo_table.report().model_dump_json()) == expected
