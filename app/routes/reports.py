import io
from datetime import date, timedelta
import pandas as pd
from flask import Blueprint, render_template, request, send_file, abort
from ..extensions import db
from ..models import Department, Employee
from ..services import report_service as rs, pdf_service, audit
from ..utils import hr_required, parse_date, month_arg

bp = Blueprint("reports", __name__, url_prefix="/reports")


def _params():
    today = date.today()
    y, m = month_arg()
    end = min(parse_date(request.args.get("end"), today), today)
    return dict(date=min(parse_date(request.args.get("date"), today), today),
                start=parse_date(request.args.get("start"), end - timedelta(days=29)), end=end, year=y, month=m,
                dept=request.args.get("department_id", type=int), employee_id=request.args.get("employee_id", type=int))


@bp.route("/")
@hr_required
def index():
    kind = request.args.get("type", "daily")
    if kind not in rs.KIND:
        kind = "daily"
    p = _params()
    rep = rs.build(kind, p)
    return render_template("reports/index.html", kind=kind, kind_type=rs.KIND[kind], reports=rs.REPORTS, rep=rep, p=p,
                           departments=Department.query.order_by(Department.name).all(),
                           employees=Employee.query.order_by(Employee.full_name).all(), qs=request.query_string.decode())


@bp.route("/export/<fmt>")
@hr_required
def export(fmt):
    kind = request.args.get("type", "daily")
    if kind not in rs.KIND or fmt not in ("xlsx", "pdf"):
        abort(404)
    rep = rs.build(kind, _params())
    audit.log("export", "report", kind, fmt)
    db.session.commit()
    name = f"{kind}_report_{date.today():%Y%m%d}"
    if fmt == "pdf":
        return send_file(pdf_service.table_pdf(rep["title"], rep["subtitle"], rep["columns"], rep["rows"]),
                         mimetype="application/pdf", download_name=name + ".pdf")
    buf = io.BytesIO()
    df = pd.DataFrame(rep["rows"], columns=rep["columns"])
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        df.to_excel(w, index=False, sheet_name="Report", startrow=2)
        ws = w.sheets["Report"]
        ws["A1"], ws["A2"] = rep["title"], rep["subtitle"]
        for idx, col in enumerate(rep["columns"], 1):
            ws.column_dimensions[ws.cell(3, idx).column_letter].width = max(12, len(str(col)) + 3)
    buf.seek(0)
    return send_file(buf, as_attachment=True, download_name=name + ".xlsx")
