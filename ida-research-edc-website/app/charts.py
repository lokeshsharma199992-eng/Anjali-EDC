"""Native, editable Excel charts. All plotted values come from the exported cohort."""
from openpyxl.chart import BarChart, DoughnutChart, LineChart, Reference
from openpyxl.chart.data_source import AxDataSource, NumData, NumVal, StrData, StrRef, StrVal
from openpyxl.chart.series import DataPoint
from openpyxl.drawing.spreadsheet_drawing import TwoCellAnchor, AnchorMarker
from openpyxl.styles import Font, Alignment, PatternFill
from openpyxl.utils import get_column_letter

NAVY, BLUE, TEAL, CORAL, GOLD, PURPLE = "10283D", "2E71B1", "1C897A", "CF634D", "DFA134", "896DBB"


def band(ws, row, first, last, title, bg=NAVY, fg="FFFFFF", size=11):
    ws.merge_cells(start_row=row, start_column=first, end_row=row, end_column=last)
    cell = ws.cell(row, first, title)
    cell.font = Font(name="Calibri", size=size, bold=True, color=fg)
    cell.alignment = Alignment(vertical="center", indent=1, wrap_text=True)
    cell.fill = PatternFill("solid", fgColor=bg)


def _plot(ws, title, pairs, start, top, left, kind, palette):
    # Include caches for viewers that don't recalculate chart data on open.
    end = start + len(pairs) - 1
    label = Reference(ws, min_col=1, min_row=start, max_row=end)
    values = Reference(ws, min_col=6, min_row=start, max_row=end)
    chart = {"ring": DoughnutChart, "line": LineChart}.get(kind, BarChart)()
    chart.title = title
    chart.add_data(values)
    s = chart.series[0]
    s.cat = AxDataSource(strRef=StrRef(f=str(label), strCache=StrData(ptCount=len(pairs), pt=[
        StrVal(idx=i, v=k) for i, (k, _) in enumerate(pairs)])))
    s.val.numRef.numCache = NumData(formatCode="General", ptCount=len(pairs), pt=[
        NumVal(idx=i, v=v) for i, (_, v) in enumerate(pairs) if v is not None])
    if kind == "ring":
        chart.holeSize = 65
        chart.legend.position = "r"
    else:
        chart.legend = None
        chart.y_axis.delete = False
        chart.x_axis.delete = False
        chart.x_axis.tickLblPos = "low"
        if kind == "line":
            s.graphicalProperties.line.solidFill = palette[0]
            s.graphicalProperties.line.width = 34000
            s.marker.symbol = "circle"
            s.marker.size = 7
            s.marker.graphicalProperties.solidFill = palette[0]
            s.marker.graphicalProperties.line.solidFill = palette[0]
            s.smooth = False
            chart.display_blanks = "gap"
        else:
            chart.type = kind
            chart.y_axis.scaling.min = 0
            chart.y_axis.numFmt = "0"
            if max((v for _, v in pairs), default=0) < 10:
                chart.y_axis.majorUnit = 1
            chart.gapWidth = 60
            if kind == "bar":
                chart.x_axis.scaling.orientation = "maxMin"
                chart.y_axis.crosses = "max"
    if kind != "line":
        for idx in range(len(pairs)):
            point = DataPoint(idx=idx)
            point.graphicalProperties.solidFill = palette[idx % len(palette)]
            s.data_points.append(point)
    chart.anchor = TwoCellAnchor(_from=AnchorMarker(col=left-1, row=top-1),
                                 to=AnchorMarker(col=left+6, row=top+12))
    ws.add_chart(chart)


def add_dashboard(book, data):
    ws = book.create_sheet("Graphs", 0)
    ws.sheet_view.showGridLines = False
    ws.sheet_view.zoomScale = 80
    for col in range(1, 16):
        ws.column_dimensions[get_column_letter(col)].width = 2.5 if col == 8 else 12
    ws.sheet_format.defaultRowHeight = 18
    band(ws, 1, 1, 15, "IDA Research EDC    /    Study dashboard and safety analytics", size=17)
    ws.row_dimensions[1].height = 36
    band(ws, 2, 1, 15, "Active records only. Enrollment requires eligibility and obtained consent. Chart source values appear below.", "E7F1F6", NAVY)
    ws.row_dimensions[2].height = 26
    for start, stop, key, label, color in [(1, 4, "enrolled", "Enrolled", TEAL), (5, 7, "pending_screening", "Pending", "91600B"),
                                          (9, 12, "symptom_reports", "Reports", "B44934"), (13, 15, "assessments", "Assessments", BLUE)]:
        text = str(data[key]) + (f' / {data["target"]}' if key == "enrolled" else "")
        band(ws, 3, start, stop, f"{label}   {text}", color, size=13)
    ws.row_dimensions[3].height = 30

    def pairs(key, label="label", value="count"):
        return [(r[label], r[value]) for r in data[key]]

    charts = [
        ("Participant journey", pairs("journey"), 5, 1, "col", [BLUE, BLUE, TEAL, TEAL, TEAL]),
        ("Enrolled by trimester", pairs("trimester_distribution", "trimester"), 5, 9, "ring", [TEAL, BLUE, PURPLE]),
        ("Mean hemoglobin (g/dL)", pairs("hb_trend", value="mean"), 19, 1, "line", [CORAL]),
        ("Reported side effects", pairs("symptom_distribution", "symptom"), 19, 9, "bar", [BLUE]),
        ("Drug-related problems", pairs("drps"), 33, 1, "bar", [PURPLE]),
        ("Diary severity", pairs("severity"), 33, 9, "bar", [GOLD, "DB873B", CORAL]),
        ("Naranjo causality", pairs("naranjo"), 47, 1, "ring", [CORAL, GOLD, BLUE, "9DADBC"]),
    ]
    band(ws, 47, 9, 15, "Weekly diary frequency", TEAL)
    band(ws, 48, 9, 11, "Symptom", "E7F1F6", NAVY)
    for i, week in enumerate(data["weeks"]):
        ws.cell(48, 12+i, f"Week {week}").font = Font(bold=True, color=NAVY)
    for row, item in enumerate(data["heat"], 49):
        ws.row_dimensions[row].height = 25
        band(ws, row, 9, 11, item["label"], "F0F5F8", NAVY, 10)
        for i, cell in enumerate(item["cells"]):
            pct = cell["pct"]
            value = ws.cell(row, 12+i, pct/100 if pct is not None else "—")
            value.number_format = "0.0%"
            value.alignment = Alignment(horizontal="center", vertical="center")
            value.fill = PatternFill("solid", fgColor=("EDF2F5" if pct is None else
                "FBEEE8" if pct < 15 else "F3C5B8" if pct < 30 else "E79784" if pct < 50 else "C45841"))
            value.font = Font(bold=True, color="FFFFFF" if (pct or 0) >= 50 else NAVY)
    for row, note in enumerate((
        "Each cell counts distinct participants reporting severity above zero among those recording that symptom that week.",
        "Week 1 begins at iron initiation, falling back to baseline visit then admission. A dash means no observations.",
        "Hb uses baseline then ordered follow-ups. Only explicitly final visits count as completed. Blank Hb means missing.",
    ), 56):
        band(ws, row, 9, 15, note, "F0F5F8", NAVY, 10)
        ws.row_dimensions[row].height = 32
    band(ws, 61, 1, 15, "Chart source values    /    Snapshot at export", size=13)
    ws.row_dimensions[61].height = 26
    row = 62
    for title, values, top, left, kind, colors in charts:
        band(ws, row, 1, 5, title, BLUE)
        band(ws, row, 6, 7, "Mean" if kind == "line" else "Count", BLUE)
        if kind == "line":
            band(ws, row, 9, 10, "Observations", BLUE)
        row += 1
        for index, (key, value) in enumerate(values):
            band(ws, row+index, 1, 5, key, "F0F5F8", NAVY)
            ws.cell(row+index, 6, value).font = Font(color=NAVY, bold=True)
            if kind == "line":
                ws.cell(row+index, 9, data["hb_trend"][index]["n"])
        _plot(ws, title, values, row, top, left, kind, colors)
        row += len(values) + 1
    ws.freeze_panes = "A4"
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = "portrait"
    ws.page_setup.paperSize = ws.PAPERSIZE_A3
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1
    ws.print_area = "A1:O60"
    book.active = 0
