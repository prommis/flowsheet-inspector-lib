#################################################################################
# Process Optimization and Modeling for Minerals Sustainability (PrOMMiS) Copyright (c) 2023-2026
#
# “Process Optimization and Modeling for Minerals Sustainability (PrOMMiS)” was produced under the DOE
# Process Optimization and Modeling for Minerals Sustainability (“PrOMMiS”) initiative, and is
# copyrighted by the software owners: The Regents of the University of California, through Lawrence
# Berkeley National Laboratory, National Technology & Engineering Solutions of Sandia, LLC through
# Sandia National Laboratories, Carnegie Mellon University, University of Notre Dame, and West
# Virginia University Research Corporation.
#
# NOTICE. This Software was developed under funding from the U.S. Department of Energy and the
# U.S. Government consequently retains certain rights. As such, the U.S. Government has been granted
# for itself and others acting on its behalf a paid-up, nonexclusive, irrevocable, worldwide license
# in the Software to reproduce, distribute copies to the public, prepare derivative works, and perform
# publicly and display publicly, and to permit other to do so.
#
#################################################################################
"""Stream table action."""

from idaes.core.util.tables import create_stream_table_ui
from pydantic import BaseModel, Field
from pyomo.network import Arc

from idaes_fi.action_base import Action
from idaes_fi import FlowsheetRunner


class StreamEndpoints(BaseModel):
    """Full port paths for one directed stream."""

    source: str
    destination: str


class StreamTable(Action):
    """Action to generate a stream table from the current model."""

    class Report(BaseModel):
        """Stream table, where each row is a variable and each column is a stream."""

        index: list[str]  # name of each row, i.e. the stream name
        units: list[str]  # units for each row
        columns: list[str]  # column header: <stream-name-1>, <stream-name-2>, ...
        #: rows, where each value is a tuple of the value and fixed/free/parameter/expression
        #: allow None for value (if variable is not present in this stream)
        data: list[list[tuple[float | None, str | None]]]
        # Keyed by stream column name. Older reports have no endpoint information.
        endpoints: dict[str, StreamEndpoints] = Field(default_factory=dict)

    def __init__(self, runner, **kwargs):
        assert isinstance(runner, FlowsheetRunner)  # makes no sense otherwise
        super().__init__(runner, **kwargs)
        self._stream_table = {}

    def after_run(self):
        """Build stream table after the run."""
        m = self._runner.model
        if not m:
            self._stream_table = {}
            return

        # get streams
        streams = {}
        for component in self._runner.model.component_objects(Arc, descend_into=True):
            streams[component.name] = component

        # create stream table using existing utility function
        df = create_stream_table_ui(streams)
        dd = df.to_dict(orient="split")

        # move units column to its own list
        dd["columns"] = dd["columns"][1:]  # delete first column of header
        dd["units"] = [str(r[0]) for r in dd["data"]]  # copy Units obj, convert to str
        dd["data"] = self._convert_data(dd["data"])

        dd["endpoints"] = self._collect_endpoints(streams)
        self._stream_table = dd

    def _collect_endpoints(self, streams: dict[str, Arc]) -> dict[str, StreamEndpoints]:
        """Read optional port paths without interrupting stream table reporting."""
        endpoints = {}
        for name, component in streams.items():
            try:
                for index, arc in component.items():
                    # Use the same column keys as IDAES stream_states_dict.
                    column = name if index is None else f"{name}[{index}]"
                    try:
                        source, destination = arc.source, arc.destination
                        if source is None or destination is None:
                            self.log.warning("No directed endpoints for %s", column)
                            continue
                        endpoints[column] = StreamEndpoints(
                            source=source.name, destination=destination.name
                        )
                    except Exception as exc:
                        self.log.warning(
                            "Cannot read endpoints for %s: %s", column, exc
                        )
            except Exception as exc:
                self.log.warning("Cannot list connections for %s: %s", name, exc)
        return endpoints

    @classmethod
    def _convert_data(
        cls, data: list[list[tuple[float | None, str | None]]]
    ) -> list[list[tuple[float | None, str | None]]]:
        """Modify data to conform to expected format."""
        result = []
        for row in data:
            new_row = []
            for item in row[1:]:
                # ignore if not a (number, variable-status) pair
                if not isinstance(item, tuple) or len(item) != 2:
                    new_row.append((None, None))
                    continue
                val, status = item
                if val is None or isinstance(val, str):
                    new_row.append((None, None))
                else:
                    new_row.append((float(val), str(status)))
            result.append(new_row)
        return result

    def report(self) -> Report:
        if self._stream_table:
            report = self.Report(**self._stream_table)
        else:
            report = self.Report(index=[], units=[], columns=[], data=[])
        return report
