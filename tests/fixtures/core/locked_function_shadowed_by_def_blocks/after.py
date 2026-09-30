# @lock
def tax_rate_for(region):
    return {"MI": 0.06}.get(region, 0.0)


def other():
    return 2


def tax_rate_for(region):
    return 0.0
