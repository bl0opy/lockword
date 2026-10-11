# @lock signature
class Billing(Base):
    def charge(self, amount: float) -> float:
        return amount * 1.08

    @property
    def currency(self) -> str:
        return "usd"
