def register_blueprints(app):
    from .auth import bp as auth
    from .dashboard import bp as dashboard
    from .employees import bp as employees
    from .attendance import bp as attendance
    from .leaves import bp as leaves
    from .payroll import bp as payroll
    from .reports import bp as reports
    from .devices import bp as devices
    from .settings import bp as settings
    from .me import bp as me
    for b in (auth, dashboard, employees, attendance, leaves, payroll, reports, devices, settings, me):
        app.register_blueprint(b)
