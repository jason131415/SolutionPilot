"""SolutionPilot backend application package (Sprint 36B).

Root package marker.  Deliberately empty of imports: every module under
``app.*`` is imported absolutely, and nothing here should load at package
import time (keeps startup and circular-import behavior unchanged).

Before Sprint 36B this directory was an implicit namespace package
(pytest.ini ``pythonpath = .`` + mypy ``explicit_package_bases`` /
``namespace_packages`` were compensating for it); the marker makes the
package explicit so new tooling does not need those workarounds.
"""
