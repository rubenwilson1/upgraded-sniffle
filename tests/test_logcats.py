import logging
import logcats


def rec(name, msg, level=logging.WARNING):
    return logging.LogRecord(name, level, "x", 1, msg, (), None)


def test_default_all_on():
    logcats.set_enabled({})
    assert logcats.CategoryFilter().filter(rec("native_mixer", "x"))


def test_category_off_and_errors_always():
    logcats.set_enabled({"audio": False})
    f = logcats.CategoryFilter()
    assert not f.filter(rec("native_mixer", "algo"))
    assert f.filter(rec("native_mixer", "fallo", logging.ERROR))
    assert f.filter(rec("native_vst", "algo"))
    logcats.set_enabled({})


def test_event_marks_by_message():
    logcats.set_enabled({"eventos": False})
    f = logcats.CategoryFilter()
    assert not f.filter(rec("__main__", "evento X: primer audio sonando +3 ms"))
    logcats.set_enabled({})
