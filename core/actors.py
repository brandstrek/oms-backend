from dataclasses import dataclass


@dataclass(frozen=True)
class Actor:
    """Who performs an operation. Brand records store the ID and name, not a foreign key."""

    id: str
    name: str
    role: str

    @property
    def owner(self) -> bool:
        return self.role == "Owner"

    @property
    def dispatch(self) -> bool:
        return self.role in {"Owner", "Operations", "Fulfilment"}

    @property
    def returns(self) -> bool:
        return self.role in {"Owner", "Operations", "Returns"}


SYSTEM = Actor("system", "System", "Owner")
STOREFRONT = Actor("storefront", "Storefront", "Storefront")
