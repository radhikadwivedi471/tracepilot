from numpy import float_


def as_float_array(values):
    return [float_(value) for value in values]
