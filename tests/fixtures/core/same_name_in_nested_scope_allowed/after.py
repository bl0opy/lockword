# @lock
def tax_rate_for(region):
    return {"MI": 0.06}.get(region, 0.0)


def other():
    return 2


def wrapper():
    def tax_rate_for(region):
        return 0.0
    tax_rate_for = 1
    return tax_rate_for
