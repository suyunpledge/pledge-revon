"""Editable, self-contained Office charts. Word and PowerPoint share DrawingML and one data series."""
from io import BytesIO
import json

from .office_charts import COLOR
from .office_embeds import embedded_scene


def read_chart(blob):
    """Rebuild a detached snapshot from a single series. Never follow links or evaluate formulas."""
    from lxml import etree

    ns = {"c": "http://schemas.openxmlformats.org/drawingml/2006/chart",
          "a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
    if len(blob) > 256 * 1024:
        return None

    def title(node):
        return " ".join("".join(node.xpath("c:title//a:t/text()", namespaces=ns)).split())[:80]

    def cached(axis):
        cache = series.find("c:" + axis + "/*/*/c:ptCount", ns)
        if cache is None:
            raise ValueError("缺少图表数据缓存。")
        n = int(cache.get("val", "0"))
        if not 2 <= n <= 100:
            raise ValueError("超出支持的图表数据范围。")
        values = [""] * n
        for pt in cache.getparent().findall("c:pt", ns):
            i = int(pt.get("idx", "-1"))
            if not 0 <= i < n:
                raise ValueError("图表数据索引无效。")
            values[i] = pt.findtext("c:v", "", ns)
        return values

    try:
        root = etree.fromstring(blob, etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True))
        chart = root.find("c:chart", ns)
        if chart is None:
            return None
        parts = chart.findall("c:plotArea/*/c:ser", ns)
        if len(parts) != 1:
            return None
        series = parts[0]
        plot = series.getparent()
        if plot.find("c:barDir[@val='col']", ns) is not None:
            style, xs, ys = "column", cached("cat"), cached("val")
        elif plot.find("c:scatterStyle", ns) is not None:
            dots = (series.find("c:spPr/a:ln/a:noFill", ns) is not None or
                    plot.find("c:scatterStyle[@val='marker']", ns) is not None)
            style, xs, ys = "scatter" if dots else "line", cached("xVal"), cached("yVal")
        else:
            return None
        if len(xs) != len(ys):
            return None
        color = series.find(".//a:solidFill/a:srgbClr", ns)
        spec = dict(style=style, title=title(chart), xRange=f"A1:A{len(xs)}", yRange=f"B1:B{len(ys)}",
                    labels=plot.find("c:dLbls/c:showVal[@val='1']", ns) is not None,
                    color="#" + color.get("val", "") if color is not None else COLOR)
        for axis in chart.findall("c:plotArea/*", ns):
            pos = axis.find("c:axPos", ns)
            if pos is not None and title(axis):
                spec["xTitle" if pos.get("val") in ("b", "t") else "yTitle"] = title(axis)
        data = {col + str(i): v for col, values in (("A", xs), ("B", ys)) for i, v in enumerate(values, 1)}
        raw = json.dumps(dict(chart="T1.chart", spec=spec, data=data), ensure_ascii=False, separators=(",", ":"))
        return raw if embedded_scene(raw)["audit"]["plotted"] else None
    except (ValueError, etree.XMLSyntaxError):
        return None


def add_slide_chart(slide, raw, box):
    from openpyxl import Workbook
    from pptx.chart.data import CategoryChartData, XyChartData
    from pptx.dml.color import RGBColor
    from pptx.enum.chart import XL_CHART_TYPE, XL_MARKER_STYLE
    from pptx.util import Pt

    scene = embedded_scene(raw)
    spec = scene["spec"]
    style = spec.get("style", "line")
    column = style == "column"
    types = {"column": XL_CHART_TYPE.COLUMN_CLUSTERED, "line": XL_CHART_TYPE.XY_SCATTER_LINES,
             "scatter": XL_CHART_TYPE.XY_SCATTER}
    rows = [(p["category"] if column else p["x"], p["y"]) for p in scene["points"] if p["x"] is not None]
    if not rows:
        raise ValueError("图表没有可导出的数据。")
    name = spec.get("yTitle") or spec.get("title") or "数值"

    class ChartData(CategoryChartData if column else XyChartData):
        @property
        def xlsx_blob(self):
            # Write text as literal strings, including category names starting with '='.
            book = Workbook()
            sheet = book.active
            sheet.title = "Sheet1"
            for i, pair in enumerate([(spec.get("xTitle", ""), name), *rows], 1):
                for j, value in enumerate(pair, 1):
                    cell = sheet.cell(i, j, value)
                    if isinstance(value, str):
                        cell.data_type = "s"
            buffer = BytesIO()
            book.save(buffer)
            return buffer.getvalue()

    data = ChartData()
    if column:
        data.categories = [x for x, _ in rows]
        data.add_series(name, [y for _, y in rows])
    else:
        series = data.add_series(name)
        for x, y in rows:
            series.add_data_point(x, y)
    frame = slide.shapes.add_chart(types[style], *(Pt(v) for v in box), data)
    frame.name = "Revon chart"
    chart = frame.chart
    chart.has_legend = False
    color = RGBColor.from_string(spec.get("color", COLOR)[1:])
    series = chart.series[0]
    if column:
        series.format.fill.solid()
        series.format.fill.fore_color.rgb = color
    else:
        series.marker.style = XL_MARKER_STYLE.CIRCLE
        series.marker.format.fill.solid()
        series.marker.format.fill.fore_color.rgb = color
        if style == "line":
            series.format.line.color.rgb = color
        else:
            series.format.line.fill.background()
    title = spec.get("title", "")
    if "expression" in spec:
        title = (title + "   y = " + spec["expression"]).strip()
    if title:
        chart.has_title = True
        chart.chart_title.text_frame.text = title
        chart.chart_title.text_frame.paragraphs[0].font.size = Pt(14)
    for axis, key in ((chart.category_axis, "xTitle"), (chart.value_axis, "yTitle")):
        axis.tick_labels.font.size = Pt(10)
        if spec.get(key):
            axis.has_title = True
            axis.axis_title.text_frame.text = spec[key]
            axis.axis_title.text_frame.paragraphs[0].font.size = Pt(11)
    if spec.get("labels") and not column:
        # python-pptx has no CT_ScatterChart.dLbls accessor.
        from pptx.oxml import parse_xml
        from pptx.oxml.ns import nsdecls
        plot = chart.plots[0]._element
        plot.xpath("./c:axId")[0].addprevious(parse_xml(
            f'<c:dLbls {nsdecls("c")}><c:showVal val="1"/></c:dLbls>'))
    elif spec.get("labels"):
        chart.plots[0].has_data_labels = True
        chart.plots[0].data_labels.show_value = True
        chart.plots[0].data_labels.font.size = Pt(10)
    return chart


def add_word_chart(paragraph, raw):
    from docx.opc.constants import CONTENT_TYPE as CT, RELATIONSHIP_TYPE as RT
    from docx.opc.part import Part
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls
    from pptx import Presentation

    # Word and PowerPoint use the same chart part. Transfer only that part and the
    # literal workbook, preserving the chart's internal relationship identifier.
    deck = Presentation()
    chart = add_slide_chart(deck.slides.add_slide(deck.slide_layouts[6]), raw, [0, 0, 430, 215])
    document = paragraph.part
    package = document.package
    part = Part(package.next_partname("/word/charts/chart%d.xml"), CT.DML_CHART, chart.part.blob, package)
    workbook = Part(package.next_partname("/word/embeddings/chart%d.xlsx"), CT.SML_SHEET,
                    chart.part.part_related_by(RT.PACKAGE).blob, package)
    rid_data = next(r.rId for r in chart.part.rels.values() if r.reltype == RT.PACKAGE)
    if part.relate_to(workbook, RT.PACKAGE) != rid_data:
        raise ValueError("无法关联图表工作簿。")
    rid = document.relate_to(part, RT.CHART)
    uid = document.next_id
    drawing = parse_xml(f'<wp:inline {nsdecls("wp","a","c","r")}>'
                        f'<wp:extent cx="5461000" cy="2730500"/><wp:docPr id="{uid}" name="Revon chart {uid}"/>'
                        '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/chart">'
                        f'<c:chart r:id="{rid}"/></a:graphicData></a:graphic></wp:inline>')
    paragraph.add_run().add_break()
    paragraph.add_run()._r.add_drawing(drawing)
