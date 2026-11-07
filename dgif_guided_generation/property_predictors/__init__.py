"""Property predictors and discriminator modules for DGIF guidance."""
from dgif_guided_generation.property_predictors.base import BasePropertyDiscriminator
from dgif_guided_generation.property_predictors.thermostability import ThermostabilityDiscriminator
from dgif_guided_generation.property_predictors.solubility import SolubilityDiscriminator
from dgif_guided_generation.property_predictors.mock import MockPropertyDiscriminator

__all__ = [
    "BasePropertyDiscriminator",
    "ThermostabilityDiscriminator",
    "SolubilityDiscriminator",
    "MockPropertyDiscriminator",
]
