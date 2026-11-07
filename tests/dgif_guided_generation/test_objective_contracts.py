"""
Unit and regression tests for DGIF guidance objective contracts, validation rules, and telemetry.
"""
import math
import pytest
from pydantic import ValidationError

from dgif_guided_generation.exceptions import (
    InvalidGuidanceConfigError,
    IncompatibleObjectiveDimensionsError,
    UnverifiedSemanticsError,
)
from dgif_guided_generation.objective_contracts import (
    SolubilityObjectiveContract,
    ThermostabilityObjectiveContract,
    KLRegularizationContract,
    GradientNormalizationContract,
    DGIFGuidanceObjectiveContract,
    DGIFObjectiveTelemetry,
)


# ==============================================================================
# 1. Configuration & Factory Mode Tests
# ==============================================================================

def test_strict_reference_factory_defaults():
    """Validates creation of strict_reference contract with audited reference defaults."""
    contract = DGIFGuidanceObjectiveContract.create_strict_reference(
        property_mode="both",
        kl_scale=0.5,
        step_size=0.5,
        gamma=1.5,
    )
    assert contract.objective_mode == "strict_reference"
    assert contract.property_mode == "both"
    assert contract.solubility_weight == 3.0
    assert contract.thermostability_weight == 1.0
    assert contract.weight_provenance == "reference_defaults"
    assert contract.is_provisional_weights is False

    # Check KL and normalization variants
    assert contract.kl_contract.variant == "probability_ratio_reference"
    assert contract.kl_contract.direction == "forward_kl_perturbed_to_unperturbed"
    assert contract.gradient_normalization_contract.variant == "asymmetric_reference"
    assert contract.gradient_normalization_contract.epsilon == 1e-15


def test_corrected_experimental_factory_defaults():
    """Validates creation of corrected_experimental contract with experimental contracts."""
    contract = DGIFGuidanceObjectiveContract.create_corrected_experimental(
        property_mode="both",
        solubility_weight=2.0,
        thermostability_weight=1.5,
        weight_provenance="explicit",
        kl_scale=0.2,
        epsilon=1e-12,
        gamma=1.0,
    )
    assert contract.objective_mode == "corrected_experimental"
    assert contract.property_mode == "both"
    assert contract.solubility_weight == 2.0
    assert contract.thermostability_weight == 1.5
    assert contract.weight_provenance == "explicit"
    assert contract.is_provisional_weights is False

    # Check KL and normalization variants
    assert contract.kl_contract.variant == "log_space_stable"
    assert contract.kl_contract.direction == "forward_kl_perturbed_to_unperturbed"
    assert contract.gradient_normalization_contract.variant == "symmetric_per_tensor"
    assert contract.gradient_normalization_contract.epsilon == 1e-12


def test_provisional_weights_provenance():
    """Ensures provisional weights are explicitly marked and recorded in provenance."""
    contract = DGIFGuidanceObjectiveContract.create_corrected_experimental(
        property_mode="both",
        solubility_weight=1.0,
        thermostability_weight=1.0,
        weight_provenance="provisional_defaults",
    )
    assert contract.weight_provenance == "provisional_defaults"
    assert contract.is_provisional_weights is True

    prov = contract.to_provenance_dict()
    assert prov["weight_provenance"] == "provisional_defaults"
    assert prov["is_provisional_weights"] is True


def test_corrected_experimental_cannot_silently_inherit_reference_defaults():
    """Ensures corrected_experimental mode cannot use weight_provenance='reference_defaults'."""
    solu = SolubilityObjectiveContract(
        mode="corrected_experimental",
        objective_type="two_class_cross_entropy",
    )
    thermo = ThermostabilityObjectiveContract(
        mode="corrected_experimental",
        objective_type="direct_regression",
    )
    kl = KLRegularizationContract(variant="log_space_stable")
    norm = GradientNormalizationContract(
        variant="symmetric_per_tensor",
        epsilon_placement="scalar_norm_symmetric",
    )

    with pytest.raises(InvalidGuidanceConfigError, match="cannot inherit 'reference_defaults'"):
        DGIFGuidanceObjectiveContract(
            objective_mode="corrected_experimental",
            property_mode="both",
            solubility_contract=solu,
            thermostability_contract=thermo,
            kl_contract=kl,
            gradient_normalization_contract=norm,
            solubility_weight=3.0,
            thermostability_weight=1.0,
            weight_provenance="reference_defaults",
        )


def test_invalid_numerical_weights():
    """Ensures non-finite, negative, or all-zero dual weights are rejected."""
    with pytest.raises(InvalidGuidanceConfigError, match="non-negative"):
        DGIFGuidanceObjectiveContract.create_corrected_experimental(
            property_mode="both",
            solubility_weight=-1.0,
            thermostability_weight=1.0,
            weight_provenance="explicit",
        )

    with pytest.raises(InvalidGuidanceConfigError, match="finite"):
        DGIFGuidanceObjectiveContract.create_corrected_experimental(
            property_mode="both",
            solubility_weight=float("nan"),
            thermostability_weight=1.0,
            weight_provenance="explicit",
        )

    with pytest.raises(InvalidGuidanceConfigError, match="at least one non-zero weight"):
        DGIFGuidanceObjectiveContract.create_corrected_experimental(
            property_mode="both",
            solubility_weight=0.0,
            thermostability_weight=0.0,
            weight_provenance="explicit",
        )


# ==============================================================================
# 2. Solubility Objective Contract Tests
# ==============================================================================

def test_solubility_strict_reference_contract():
    """Validates solubility reference contract requires output_dim=2 and target [1.0, 1.0]."""
    contract = SolubilityObjectiveContract(
        mode="strict_reference",
        objective_type="bce_with_logits_reference",
        output_dim=2,
        reference_target_values=[1.0, 1.0],
    )
    assert contract.output_dim == 2
    assert contract.reference_target_values == [1.0, 1.0]
    assert contract.objective_validation_status == "reference_unverified"
    assert contract.checkpoint_training_objective_verified is False
    assert any("BCEWithLogitsLoss against [1.0, 1.0]" in lim for lim in contract.known_limitations)


def test_solubility_reference_invalid_target_values():
    """Ensures strict_reference rejects target values other than [1.0, 1.0]."""
    with pytest.raises(InvalidGuidanceConfigError, match="requires reference_target_values=\\[1.0, 1.0\\]"):
        SolubilityObjectiveContract(
            mode="strict_reference",
            objective_type="bce_with_logits_reference",
            output_dim=2,
            reference_target_values=[0.0, 1.0],
        )


def test_solubility_corrected_experimental_contract():
    """Validates solubility corrected contract requires CrossEntropy and retains unverified status."""
    contract = SolubilityObjectiveContract(
        mode="corrected_experimental",
        objective_type="two_class_cross_entropy",
        output_dim=2,
        target_class=1,
    )
    assert contract.output_dim == 2
    assert contract.target_class == 1
    assert contract.checkpoint_training_objective_verified is False
    assert contract.objective_validation_status == "unverified"
    assert any("training semantics remain unverified" in lim for lim in contract.known_limitations)


def test_solubility_cannot_claim_verified_checkpoint():
    """Ensures metadata cannot claim checkpoint training objective is verified."""
    with pytest.raises(InvalidGuidanceConfigError, match="cannot be True for existing checkpoints"):
        SolubilityObjectiveContract(
            mode="corrected_experimental",
            objective_type="two_class_cross_entropy",
            output_dim=2,
            checkpoint_training_objective_verified=True,
        )


def test_solubility_incompatible_dimensions():
    """Ensures any output_dim other than 2 is strictly rejected."""
    with pytest.raises(IncompatibleObjectiveDimensionsError, match="output_dim=2"):
        SolubilityObjectiveContract(
            mode="corrected_experimental",
            objective_type="two_class_cross_entropy",
            output_dim=1,
        )


# ==============================================================================
# 3. Thermostability Objective Contract Tests
# ==============================================================================

def test_thermostability_strict_reference_contract():
    """Validates thermostability reference double-sigmoid contract and difference input."""
    contract = ThermostabilityObjectiveContract(
        mode="strict_reference",
        objective_type="double_sigmoid_bce_reference",
        output_dim=1,
        guidance_representation_type="difference",
        training_representation_type="absolute_pooled",
    )
    assert contract.output_dim == 1
    assert contract.regression_target == "ddG"
    assert contract.ddg_sign_convention == "positive_is_stabilizing"
    assert contract.representation_input_distribution_validated is False
    assert contract.objective_validation_status == "reference_unverified"
    assert any("double-sigmoid" in lim for lim in contract.known_limitations)


def test_thermostability_corrected_experimental_contract():
    """Validates thermostability corrected direct-regression contract and sign convention."""
    contract = ThermostabilityObjectiveContract(
        mode="corrected_experimental",
        objective_type="direct_regression",
        output_dim=1,
        regression_target="ddG",
        ddg_sign_convention="positive_is_stabilizing",
    )
    assert contract.output_dim == 1
    assert contract.objective_type == "direct_regression"
    assert contract.representation_input_distribution_validated is False
    assert contract.objective_validation_status == "unverified"
    assert any("input distribution shift is unvalidated" in lim for lim in contract.known_limitations)


def test_thermostability_cannot_claim_validated_distribution():
    """Ensures metadata cannot claim difference input distribution is validated on absolute head."""
    with pytest.raises(InvalidGuidanceConfigError, match="cannot be True"):
        ThermostabilityObjectiveContract(
            mode="corrected_experimental",
            objective_type="direct_regression",
            output_dim=1,
            representation_input_distribution_validated=True,
        )


def test_thermostability_incompatible_dimensions():
    """Ensures any output_dim other than 1 is strictly rejected."""
    with pytest.raises(IncompatibleObjectiveDimensionsError, match="output_dim=1"):
        ThermostabilityObjectiveContract(
            mode="corrected_experimental",
            objective_type="direct_regression",
            output_dim=2,
        )


# ==============================================================================
# 4. KL and Gradient Normalization Tests
# ==============================================================================

def test_kl_regularization_validation():
    """Validates KL variants, scale finiteness, and direction preservation."""
    kl_ref = KLRegularizationContract(
        direction="forward_kl_perturbed_to_unperturbed",
        variant="probability_ratio_reference",
        kl_scale=0.5,
    )
    assert kl_ref.direction == "forward_kl_perturbed_to_unperturbed"
    assert "NaN" in kl_ref.known_limitations[0]

    kl_corr = KLRegularizationContract(
        direction="forward_kl_perturbed_to_unperturbed",
        variant="log_space_stable",
        kl_scale=0.2,
    )
    assert kl_corr.variant == "log_space_stable"

    with pytest.raises(InvalidGuidanceConfigError, match="finite, non-negative"):
        KLRegularizationContract(variant="log_space_stable", kl_scale=-0.1)

    with pytest.raises(InvalidGuidanceConfigError, match="finite, non-negative"):
        KLRegularizationContract(variant="log_space_stable", kl_scale=float("inf"))


def test_gradient_normalization_validation():
    """Validates gradient normalization variants and epsilon placement."""
    norm_ref = GradientNormalizationContract(
        variant="asymmetric_reference",
        epsilon_placement="asymmetric_k_scalar_v_tensor",
        epsilon=1e-15,
        gamma=1.5,
    )
    assert norm_ref.target_sublayers == [0, 2, 4, 6, 8, 10, 12, 14]
    assert any("asymmetric" in lim for lim in norm_ref.known_limitations)

    norm_corr = GradientNormalizationContract(
        variant="symmetric_per_tensor",
        epsilon_placement="scalar_norm_symmetric",
        epsilon=1e-12,
        gamma=1.0,
    )
    assert norm_corr.variant == "symmetric_per_tensor"

    with pytest.raises(InvalidGuidanceConfigError, match="positive float"):
        GradientNormalizationContract(
            variant="symmetric_per_tensor",
            epsilon_placement="scalar_norm_symmetric",
            epsilon=0.0,
        )

    with pytest.raises(InvalidGuidanceConfigError, match="non-negative float"):
        GradientNormalizationContract(
            variant="symmetric_per_tensor",
            epsilon_placement="scalar_norm_symmetric",
            epsilon=1e-12,
            gamma=-1.0,
        )


# ==============================================================================
# 5. Property Selection & Isolation Tests
# ==============================================================================

def test_single_property_solubility_isolation():
    """Verifies that selecting 'solubility' does not require thermostability contract."""
    contract = DGIFGuidanceObjectiveContract.create_strict_reference(
        property_mode="solubility",
    )
    assert contract.property_mode == "solubility"
    assert contract.solubility_contract is not None
    assert contract.thermostability_contract is None
    assert contract.solubility_weight == 3.0
    assert contract.thermostability_weight == 0.0

    prov = contract.to_provenance_dict()
    assert prov["solubility"] is not None
    assert prov["thermostability"] is None


def test_single_property_thermostability_isolation():
    """Verifies that selecting 'thermostability' does not require solubility contract."""
    contract = DGIFGuidanceObjectiveContract.create_strict_reference(
        property_mode="thermostability",
    )
    assert contract.property_mode == "thermostability"
    assert contract.thermostability_contract is not None
    assert contract.solubility_contract is None
    assert contract.thermostability_weight == 1.0
    assert contract.solubility_weight == 0.0

    prov = contract.to_provenance_dict()
    assert prov["thermostability"] is not None
    assert prov["solubility"] is None


def test_dual_property_requires_both_contracts():
    """Verifies that selecting 'both' requires both property contracts."""
    solu = SolubilityObjectiveContract(
        mode="strict_reference",
        objective_type="bce_with_logits_reference",
        reference_target_values=[1.0, 1.0],
    )
    kl = KLRegularizationContract(variant="probability_ratio_reference")
    norm = GradientNormalizationContract(
        variant="asymmetric_reference",
        epsilon_placement="asymmetric_k_scalar_v_tensor",
    )

    with pytest.raises(InvalidGuidanceConfigError, match="requires thermostability_contract"):
        DGIFGuidanceObjectiveContract(
            objective_mode="strict_reference",
            property_mode="both",
            solubility_contract=solu,
            thermostability_contract=None,
            kl_contract=kl,
            gradient_normalization_contract=norm,
            weight_provenance="reference_defaults",
        )


# ==============================================================================
# 6. Telemetry & Gating Assertion Tests
# ==============================================================================

def test_objective_telemetry_valid():
    """Validates telemetry contract records individual property observations without fabrication."""
    telemetry = DGIFObjectiveTelemetry(
        solubility_loss=0.824,
        thermostability_loss=0.512,
        kl_loss=0.315,
        total_weighted_loss=3.299,
        solubility_grad_norm=1.84,
        thermostability_grad_norm=2.61,
        grad_cosine_similarity=0.084,
        active_weights={"solubility": 3.0, "thermostability": 1.0},
        numerical_validity_status="valid",
    )
    assert telemetry.solubility_loss == 0.824
    assert telemetry.thermostability_loss == 0.512
    assert telemetry.numerical_validity_status == "valid"


def test_objective_telemetry_rejects_unmarked_nan():
    """Ensures non-finite floats in telemetry are rejected unless status is marked nan_detected."""
    with pytest.raises(ValueError, match="Non-finite telemetry values detected"):
        DGIFObjectiveTelemetry(
            solubility_loss=float("nan"),
            numerical_validity_status="valid",
        )

    # Allowed when status is nan_detected
    t_nan = DGIFObjectiveTelemetry(
        solubility_loss=float("nan"),
        numerical_validity_status="nan_detected",
    )
    assert math.isnan(t_nan.solubility_loss)


def test_gating_assertion_behavior():
    """Ensures gating assertions prevent silent execution when verified semantics are required."""
    contract = DGIFGuidanceObjectiveContract.create_corrected_experimental(
        property_mode="both",
        weight_provenance="explicit",
    )
    # Default without requirement passes
    contract.assert_execution_allowed(require_verified_semantics=False)

    # When require_verified_semantics=True, raises UnverifiedSemanticsError
    with pytest.raises(UnverifiedSemanticsError, match="unverified semantics detected"):
        contract.assert_execution_allowed(require_verified_semantics=True)


def test_provenance_checkpoint_hash_preservation():
    """Ensures supplied checkpoint hashes and paths are preserved in serialized provenance."""
    contract = DGIFGuidanceObjectiveContract.create_strict_reference(
        property_mode="both",
        solubility_checkpoint_path="checkpoints/solu.pt",
        solubility_checkpoint_sha256="d84472fc2d046cb523e211812d180a348763df7f13d68ca36c0158043e7fa24f",
        thermostability_checkpoint_path="checkpoints/thermo.pt",
        thermostability_checkpoint_sha256="668fa4b040544108b94e664bf955efa4040ac0ed00daf48898d7090f77746a86",
    )
    prov = contract.to_provenance_dict()
    assert prov["solubility"]["checkpoint_path"] == "checkpoints/solu.pt"
    assert prov["solubility"]["checkpoint_sha256"] == "d84472fc2d046cb523e211812d180a348763df7f13d68ca36c0158043e7fa24f"
    assert prov["thermostability"]["checkpoint_path"] == "checkpoints/thermo.pt"
    assert prov["thermostability"]["checkpoint_sha256"] == "668fa4b040544108b94e664bf955efa4040ac0ed00daf48898d7090f77746a86"
