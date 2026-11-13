#include <Python.h>

struct counts { long events[4][2]; };

static int
count_reference(PyObject *obj, PyRefTracerEvent event, void *data)
{
    struct counts *counts = data;
    if (event != PyRefTracer_CREATE && event != PyRefTracer_DESTROY) {
        return 0;
    }
    int type = PyFloat_CheckExact(obj) ? 0 : PyLong_CheckExact(obj) ? 1 :
               PyList_CheckExact(obj) ? 2 : PyTuple_CheckExact(obj) ? 3 : -1;
    if (type >= 0) {
        counts->events[type][event == PyRefTracer_CREATE ? 0 : 1]++;
    }
    return 0;
}

static PyObject *
probe(PyObject *self, PyObject *unused)
{
    struct counts counts = {{{0}}};
    PyObject *objects[4][256] = {{NULL}};
    if (PyRefTracer_GetTracer(NULL) != NULL) {
        PyErr_SetString(PyExc_RuntimeError, "reference probe requires no installed tracer");
        return NULL;
    }
    int gc_enabled = PyGC_IsEnabled();
    int installed = 0, failed = 0;
    PyObject *exc_type = NULL, *exc_value = NULL, *exc_tb = NULL;
    (void)self;
    (void)unused;
    PyGC_Disable();
    if (PyRefTracer_SetTracer(count_reference, &counts) < 0) {
        failed = 1;
        goto cleanup;
    }
    installed = 1;
    for (int round = 0; round < 2; round++) {
        for (int i = 0; i < 256; i++) {
            objects[0][i] = PyFloat_FromDouble((double)i + 0.25);
            if (objects[0][i] == NULL) {
                failed = 1;
                goto cleanup;
            }
            objects[1][i] = PyLong_FromLong(1000000 + i);
            if (objects[1][i] == NULL) {
                failed = 1;
                goto cleanup;
            }
            objects[2][i] = PyList_New(1);
            if (objects[2][i] == NULL) {
                failed = 1;
                goto cleanup;
            }
            objects[3][i] = PyTuple_New(1);
            if (objects[3][i] == NULL) {
                failed = 1;
                goto cleanup;
            }
            PyList_SET_ITEM(objects[2][i], 0, Py_NewRef(Py_None));
            PyTuple_SET_ITEM(objects[3][i], 0, Py_NewRef(Py_None));
            if (Py_REFCNT(objects[0][i]) != 1 || Py_REFCNT(objects[1][i]) != 1 ||
                Py_REFCNT(objects[2][i]) != 1 || Py_REFCNT(objects[3][i]) != 1 ||
                PyFloat_AsDouble(objects[0][i]) != (double)i + 0.25 ||
                PyLong_AsLong(objects[1][i]) != 1000000 + i ||
                PyList_GetItem(objects[2][i], 0) != Py_None ||
                PyTuple_GetItem(objects[3][i], 0) != Py_None) {
                failed = 1;
                goto cleanup;
            }
        }
        for (int t = 0; t < 4; t++) {
            for (int i = 0; i < 256; i++) {
                Py_CLEAR(objects[t][i]);
            }
        }
    }
cleanup:
    if (PyErr_Occurred()) {
        PyErr_Fetch(&exc_type, &exc_value, &exc_tb);
    }
    for (int t = 0; t < 4; t++) {
        for (int i = 0; i < 256; i++) {
            Py_CLEAR(objects[t][i]);
        }
    }
    if (installed && PyRefTracer_SetTracer(NULL, NULL) < 0) {
        failed = 1;
    }
    if (gc_enabled) {
        PyGC_Enable();
    }
    if (exc_type != NULL) {
        PyErr_Restore(exc_type, exc_value, exc_tb);
    }
    if (failed) {
        if (!PyErr_Occurred()) {
            PyErr_SetString(PyExc_AssertionError, "reference initialization probe failed");
        }
        return NULL;
    }
    return Py_BuildValue("((ll)(ll)(ll)(ll))",
        counts.events[0][0], counts.events[0][1], counts.events[1][0], counts.events[1][1],
        counts.events[2][0], counts.events[2][1], counts.events[3][0], counts.events[3][1]);
}

static PyMethodDef methods[] = {
    {"run", probe, METH_NOARGS, NULL},
    {NULL, NULL, 0, NULL}
};
static struct PyModuleDef module = {PyModuleDef_HEAD_INIT, "_reference_probe", NULL, -1, methods};
PyMODINIT_FUNC PyInit__reference_probe(void) { return PyModule_Create(&module); }
