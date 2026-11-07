"""
Guidance objective contracts, configuration data models, and validation rules for DGIF.

Defines strict dual-mode contracts:
  1. strict_reference: Faithful reproduction of reference repository behavior and defects.
  2. corrected_experimental: Statistically and numerically justified alternatives for controlled research.
"""
import math
from typing import Optional, Dict, Any, List, Literal
from pydantic import BaseModel, Field, model_validator

from dgif_guided_generation.exceptions import (
    InvalidGuidanceConfigError,
    InvalidObjectiveModeError,
    InvalidPropertyModeError,
    IncompatibleObjectiveDimensionsError,
    UnverifiedSemanticsError,
)

ObjectiveMode = Literal["strict_reference", "corrected_experimental"]
PropertyMode = Literal["thermostability", "solubility", "both"]
ValidationStatus = Literal["unverified", "reference_unverified", "validated"]
KLVariant = Literal["probability_ratio_reference", "log_space_stable"]
GradientNormVariant = Literal["asymmetric_reference", "symmetric_per_tensor"]


class SolubilityObjectiveContract(BaseModel):
    """
    Contract governing the solubility discriminator guidance objective.
    
    In strict_reference:
      - Architecture output: 2 raw logits [z0 (insoluble), z1 (soluble)]
      - Objective: BCEWithLogitsLoss against target [1.0, 1.0]
      - Known limitation: Pushes both logits upward rather than mutually exclusive class separation.
      
    In corrected_experimental:
      - Objective: Two-class CrossEntropy targeting class 1 (soluble)
      - Status: unverified (the downloaded checkpoint training semantics for CrossEntropy are unverified).
    """
    mode: ObjectiveMode = Field(
        ...,
        description="Objective mode ('strict_reference' or 'corrected_experimental')"
    )
    objective_type: Literal["bce_with_logits_reference", "two_class_cross_entropy"] = Field(
        ...,
        description="Mathematical objective formulation"
    )
    output_dim: int = Field(
        2,
        description="Expected discriminator output dimension (2 logits for insoluble/soluble)"
    )
    class_mapping: Dict[int, str] = Field(
        default_factory=lambda: {0: "insoluble", 1: "soluble"},
        description="Mapping from class indices to semantic property categories"
    )
    target_class: int = Field(
        1,
        description="Target class index representing soluble proteins"
    )
    reference_target_values: Optional[List[float]] = Field(
        None,
        description="Explicit target tensor values for reference BCE loss ([1.0, 1.0])"
    )
    checkpoint_training_objective_verified: bool = Field(
        False,
        description="Whether training objective of the loaded checkpoint is strictly verified"
    )
    objective_validation_status: ValidationStatus = Field(
        "unverified",
        description="Audit status of the guidance objective"
    )
    known_limitations: List[str] = Field(
        default_factory=list,
        description="Documented scientific or mathematical limitations"
    )
    checkpoint_path: Optional[str] = Field(
        None,
        description="Filesystem path to the solubility discriminator checkpoint if provided"
    )
    checkpoint_sha256: Optional[str] = Field(
        None,
        description="SHA-256 cryptographic digest of the checkpoint if provided"
    )

    @model_validator(mode="after")
    def validate_solubility_contract(self) -> "SolubilityObjectiveContract":
        if self.output_dim != 2:
            raise IncompatibleObjectiveDimensionsError(
                f"Solubility discriminator requires output_dim=2, found {self.output_dim}.",
                {"output_dim": self.output_dim}
            )

        if self.target_class not in self.class_mapping:
            raise InvalidGuidanceConfigError(
                f"Target class {self.target_class} not found in class_mapping {self.class_mapping}.",
                {"target_class": self.target_class, "class_mapping": self.class_mapping}
            )

        if self.mode == "strict_reference":
            if self.objective_type != "bce_with_logits_reference":
                raise InvalidGuidanceConfigError(
                    "strict_reference mode requires objective_type='bce_with_logits_reference'.",
                    {"mode": self.mode, "objective_type": self.objective_type}
                )
            if self.reference_target_values != [1.0, 1.0]:
                raise InvalidGuidanceConfigError(
                    "strict_reference mode requires reference_target_values=[1.0, 1.0].",
                    {"reference_target_values": self.reference_target_values}
                )
            if not self.known_limitations:
                self.known_limitations = [
                    "Reference generation objective evaluates BCEWithLogitsLoss against [1.0, 1.0], "
                    "forcing both class 0 (insoluble) and class 1 (soluble) logits toward +infinity. "
                    "This deviates from standard two-class classification."
                ]
            self.objective_validation_status = "reference_unverified"

        elif self.mode == "corrected_experimental":
            if self.objective_type != "two_class_cross_entropy":
                raise InvalidGuidanceConfigError(
                    "corrected_experimental mode requires objective_type='two_class_cross_entropy'.",
                    {"mode": self.mode, "objective_type": self.objective_type}
                )
            if self.checkpoint_training_objective_verified is True:
                raise InvalidGuidanceConfigError(
                    "checkpoint_training_objective_verified cannot be True for existing checkpoints "
                    "because training script used raw-logit NLL and official training code is unverified.",
                    {"checkpoint_training_objective_verified": self.checkpoint_training_objective_verified}
                )
            if self.objective_validation_status != "unverified":
                raise InvalidGuidanceConfigError(
                    "corrected_experimental mode must retain objective_validation_status='unverified'.",
                    {"objective_validation_status": self.objective_validation_status}
                )
            if not self.known_limitations:
                self.known_limitations = [
                    "Corrected CrossEntropy objective correctly encourages z1 - z0 > 0, but the existing "
                    "checkpoint was trained with unnormalized NLL; training semantics remain unverified."
                ]

        return self


class ThermostabilityObjectiveContract(BaseModel):
    """
    Contract governing the thermostability discriminator guidance objective.
    
    In strict_reference:
      - Architecture output: 1 scalar regression value (ddG prediction)
      - Objective: BCEWithLogitsLoss(sigmoid(prediction), 1.0) on representation difference
      - Known limitation: Double-sigmoid formulation causes artificial loss floor (~0.31326) and gradient saturation.
      
    In corrected_experimental:
      - Objective: Direct regression objective (e.g. -predicted_ddG to maximize stability)
      - Status: unverified input distribution (head trained on absolute pooled representation, not difference).
    """
    mode: ObjectiveMode = Field(
        ...,
        description="Objective mode ('strict_reference' or 'corrected_experimental')"
    )
    objective_type: Literal["double_sigmoid_bce_reference", "direct_regression"] = Field(
        ...,
        description="Mathematical objective formulation"
    )
    output_dim: int = Field(
        1,
        description="Expected discriminator output dimension (1 scalar value)"
    )
    regression_target: str = Field(
        "ddG",
        description="Predicted physical quantity (folding free energy change ddG)"
    )
    ddg_sign_convention: Literal["positive_is_stabilizing", "negative_is_stabilizing"] = Field(
        "positive_is_stabilizing",
        description="Biophysical sign convention established from training script audit"
    )
    training_representation_type: Literal["absolute_pooled", "difference"] = Field(
        "absolute_pooled",
        description="Input representation used during discriminator training"
    )
    guidance_representation_type: Literal["difference", "absolute_pooled"] = Field(
        "difference",
        description="Input representation evaluated during autoregressive guidance"
    )
    representation_input_distribution_validated: bool = Field(
        False,
        description="Whether evaluating difference vectors on this regression head is validated"
    )
    objective_validation_status: ValidationStatus = Field(
        "unverified",
        description="Audit status of the guidance objective"
    )
    known_limitations: List[str] = Field(
        default_factory=list,
        description="Documented scientific or mathematical limitations"
    )
    checkpoint_path: Optional[str] = Field(
        None,
        description="Filesystem path to the thermostability discriminator checkpoint if provided"
    )
    checkpoint_sha256: Optional[str] = Field(
        None,
        description="SHA-256 cryptographic digest of the checkpoint if provided"
    )

    @model_validator(mode="after")
    def validate_thermostability_contract(self) -> "ThermostabilityObjectiveContract":
        if self.output_dim != 1:
            raise IncompatibleObjectiveDimensionsError(
                f"Thermostability discriminator requires output_dim=1, found {self.output_dim}.",
                {"output_dim": self.output_dim}
            )

        if self.mode == "strict_reference":
            if self.objective_type != "double_sigmoid_bce_reference":
                raise InvalidGuidanceConfigError(
                    "strict_reference mode requires objective_type='double_sigmoid_bce_reference'.",
                    {"mode": self.mode, "objective_type": self.objective_type}
                )
            if self.guidance_representation_type != "difference":
                raise InvalidGuidanceConfigError(
                    "strict_reference mode requires guidance_representation_type='difference'.",
                    {"guidance_representation_type": self.guidance_representation_type}
                )
            if not self.known_limitations:
                self.known_limitations = [
                    "Reference code passes sigmoid(prediction) into BCEWithLogitsLoss, resulting in an "
                    "unintended double-sigmoid with loss floor ~0.31326 and gradient vanishing. "
                    "Evaluates representation difference on a model trained strictly on absolute representations."
                ]
            self.objective_validation_status = "reference_unverified"

        elif self.mode == "corrected_experimental":
            if self.objective_type != "direct_regression":
                raise InvalidGuidanceConfigError(
                    "corrected_experimental mode requires objective_type='direct_regression'.",
                    {"mode": self.mode, "objective_type": self.objective_type}
                )
            if self.representation_input_distribution_validated is True:
                raise InvalidGuidanceConfigError(
                    "representation_input_distribution_validated cannot be True because the head was "
                    "trained on absolute representations [norm ~3.0] and difference inputs [norm ~0.05] are out-of-distribution.",
                    {"representation_input_distribution_validated": self.representation_input_distribution_validated}
                )
            if self.objective_validation_status != "unverified":
                raise InvalidGuidanceConfigError(
                    "corrected_experimental mode must retain objective_validation_status='unverified'.",
                    {"objective_validation_status": self.objective_validation_status}
                )
            if not self.known_limitations:
                self.known_limitations = [
                    "Direct regression objective (-predicted_ddG) optimizes for stability without double-sigmoid distortion, "
                    "but evaluating step differences on an absolute-representation head means input distribution shift is unvalidated."
                ]

        return self


class KLRegularizationContract(BaseModel):
    """
    Contract governing the Kullback-Leibler divergence regularizer.
    
    Preserves direction: D_KL(P_perturbed || P_unperturbed)
    In strict_reference:
      - Evaluated via probability ratios: sum(p * log(p / q))
      - Known limitation: Vulnerable to NaN if any probability underflows to 0.0.
    In corrected_experimental:
      - Evaluated via log-space formulation: sum(exp(log_p) * (log_p - log_q))
      - Mathematically identical but immune to underflow NaNs.
    """
    direction: Literal["forward_kl_perturbed_to_unperturbed"] = Field(
        "forward_kl_perturbed_to_unperturbed",
        description="KL divergence orientation: forward KL from perturbed to unperturbed baseline"
    )
    variant: KLVariant = Field(
        ...,
        description="Computational formulation of the KL divergence"
    )
    kl_scale: float = Field(
        0.5,
        description="Scaling coefficient lambda_KL"
    )
    known_limitations: List[str] = Field(
        default_factory=list,
        description="Documented numerical or mathematical properties"
    )

    @model_validator(mode="after")
    def validate_kl_contract(self) -> "KLRegularizationContract":
        if not math.isfinite(self.kl_scale) or self.kl_scale < 0.0:
            raise InvalidGuidanceConfigError(
                f"kl_scale must be a finite, non-negative float, got {self.kl_scale}.",
                {"kl_scale": self.kl_scale}
            )

        if self.variant == "probability_ratio_reference":
            if not self.known_limitations:
                self.known_limitations = [
                    "Direct ratio calculation p * ln(p / q) in floating point produces NaN if any probability "
                    "underflows to 0.0 (0.0 * -inf = NaN)."
                ]
        elif self.variant == "log_space_stable":
            if not self.known_limitations:
                self.known_limitations = [
                    "Log-space evaluation preserves exact mathematical forward KL without probability-space division by zero."
                ]

        return self


class GradientNormalizationContract(BaseModel):
    """
    Contract governing gradient normalization and past key/value updates.
    
    In strict_reference:
      - Asymmetric epsilon placement: norm(k) + eps vs norm(v + eps).
    In corrected_experimental:
      - Symmetric per-tensor Frobenius normalization: norm(W) + eps for both keys and values.
    """
    variant: GradientNormVariant = Field(
        ...,
        description="Normalization scheme"
    )
    epsilon_placement: Literal["asymmetric_k_scalar_v_tensor", "scalar_norm_symmetric"] = Field(
        ...,
        description="Epsilon placement in the denominator"
    )
    epsilon: float = Field(
        1e-15,
        description="Small positive constant to prevent division by zero"
    )
    gamma: float = Field(
        1.5,
        description="Power parameter applied to the norm denominator"
    )
    target_sublayers: List[int] = Field(
        default_factory=lambda: [0, 2, 4, 6, 8, 10, 12, 14],
        description="Decoder incremental_state indices to convert and normalize (self-attention only)"
    )
    known_limitations: List[str] = Field(
        default_factory=list,
        description="Documented implementation properties"
    )

    @model_validator(mode="after")
    def validate_norm_contract(self) -> "GradientNormalizationContract":
        if not math.isfinite(self.epsilon) or self.epsilon <= 0.0:
            raise InvalidGuidanceConfigError(
                f"epsilon must be a finite, positive float, got {self.epsilon}.",
                {"epsilon": self.epsilon}
            )
        if not math.isfinite(self.gamma) or self.gamma < 0.0:
            raise InvalidGuidanceConfigError(
                f"gamma must be a finite, non-negative float, got {self.gamma}.",
                {"gamma": self.gamma}
            )

        if self.variant == "asymmetric_reference":
            if self.epsilon_placement != "asymmetric_k_scalar_v_tensor":
                raise InvalidGuidanceConfigError(
                    "asymmetric_reference requires epsilon_placement='asymmetric_k_scalar_v_tensor'.",
                    {"variant": self.variant, "epsilon_placement": self.epsilon_placement}
                )
            if not self.known_limitations:
                self.known_limitations = [
                    "Reference implementation applies asymmetric epsilon placement: to scalar norm for keys (norm(k) + eps), "
                    "but inside tensor norm for values (norm(v + eps))."
                ]
        elif self.variant == "symmetric_per_tensor":
            if self.epsilon_placement != "scalar_norm_symmetric":
                raise InvalidGuidanceConfigError(
                    "symmetric_per_tensor requires epsilon_placement='scalar_norm_symmetric'.",
                    {"variant": self.variant, "epsilon_placement": self.epsilon_placement}
                )
            if not self.known_limitations:
                self.known_limitations = [
                    "Symmetric per-tensor normalization adds epsilon to the scalar Frobenius norm for all tensors."
                ]

        return self


class DGIFGuidanceObjectiveContract(BaseModel):
    """
    Master contract combining property contracts, regularization, and multi-property weighting.
    
    Guarantees strict separation of strict_reference and corrected_experimental modes.
    """
    contract_version: str = Field(
        "4A.2A",
        description="Objective contract specification version"
    )
    objective_mode: ObjectiveMode = Field(
        ...,
        description="Objective mode ('strict_reference' or 'corrected_experimental')"
    )
    property_mode: PropertyMode = Field(
        ...,
        description="Selected property guidance mode ('thermostability', 'solubility', 'both')"
    )
    solubility_contract: Optional[SolubilityObjectiveContract] = Field(
        None,
        description="Solubility guidance contract (required if property_mode in ['solubility', 'both'])"
    )
    thermostability_contract: Optional[ThermostabilityObjectiveContract] = Field(
        None,
        description="Thermostability guidance contract (required if property_mode in ['thermostability', 'both'])"
    )
    kl_contract: KLRegularizationContract = Field(
        ...,
        description="Kullback-Leibler regularizer contract"
    )
    gradient_normalization_contract: GradientNormalizationContract = Field(
        ...,
        description="KV-cache gradient normalization contract"
    )
    solubility_weight: float = Field(
        1.0,
        description="Weight coefficient for solubility loss"
    )
    thermostability_weight: float = Field(
        1.0,
        description="Weight coefficient for thermostability loss"
    )
    weight_provenance: Literal["reference_defaults", "explicit", "provisional_defaults"] = Field(
        ...,
        description="Provenance of the guidance loss weights"
    )
    is_provisional_weights: bool = Field(
        False,
        description="Audit flag indicating whether weights are provisional rather than validated"
    )

    @model_validator(mode="after")
    def validate_master_contract(self) -> "DGIFGuidanceObjectiveContract":
        # 1. Validate property presence
        if self.property_mode in ("solubility", "both"):
            if self.solubility_contract is None:
                raise InvalidGuidanceConfigError(
                    f"property_mode='{self.property_mode}' requires solubility_contract to be configured.",
                    {"property_mode": self.property_mode}
                )
            if self.solubility_contract.mode != self.objective_mode:
                raise InvalidGuidanceConfigError(
                    f"solubility_contract.mode ('{self.solubility_contract.mode}') does not match "
                    f"master objective_mode ('{self.objective_mode}').",
                    {"solubility_mode": self.solubility_contract.mode, "master_mode": self.objective_mode}
                )

        if self.property_mode in ("thermostability", "both"):
            if self.thermostability_contract is None:
                raise InvalidGuidanceConfigError(
                    f"property_mode='{self.property_mode}' requires thermostability_contract to be configured.",
                    {"property_mode": self.property_mode}
                )
            if self.thermostability_contract.mode != self.objective_mode:
                raise InvalidGuidanceConfigError(
                    f"thermostability_contract.mode ('{self.thermostability_contract.mode}') does not match "
                    f"master objective_mode ('{self.objective_mode}').",
                    {"thermostability_mode": self.thermostability_contract.mode, "master_mode": self.objective_mode}
                )

        # 2. Check finiteness of weights
        if not math.isfinite(self.solubility_weight) or self.solubility_weight < 0.0:
            raise InvalidGuidanceConfigError(
                f"solubility_weight must be a finite, non-negative float, got {self.solubility_weight}.",
                {"solubility_weight": self.solubility_weight}
            )
        if not math.isfinite(self.thermostability_weight) or self.thermostability_weight < 0.0:
            raise InvalidGuidanceConfigError(
                f"thermostability_weight must be a finite, non-negative float, got {self.thermostability_weight}.",
                {"thermostability_weight": self.thermostability_weight}
            )

        # 3. Check property-specific weights
        if self.property_mode == "both":
            if (self.solubility_weight + self.thermostability_weight) <= 0.0:
                raise InvalidGuidanceConfigError(
                    "Dual-property mode ('both') requires at least one non-zero weight (both cannot be 0.0).",
                    {"solubility_weight": self.solubility_weight, "thermostability_weight": self.thermostability_weight}
                )
        elif self.property_mode == "solubility":
            if self.solubility_weight <= 0.0:
                raise InvalidGuidanceConfigError(
                    "Single-property mode 'solubility' requires solubility_weight > 0.0.",
                    {"solubility_weight": self.solubility_weight}
                )
            self.thermostability_weight = 0.0
        elif self.property_mode == "thermostability":
            if self.thermostability_weight <= 0.0:
                raise InvalidGuidanceConfigError(
                    "Single-property mode 'thermostability' requires thermostability_weight > 0.0.",
                    {"thermostability_weight": self.thermostability_weight}
                )
            self.solubility_weight = 0.0

        # 4. Check mode-specific constraints
        if self.objective_mode == "strict_reference":
            if self.kl_contract.variant != "probability_ratio_reference":
                raise InvalidGuidanceConfigError(
                    "strict_reference requires kl_contract.variant='probability_ratio_reference'.",
                    {"variant": self.kl_contract.variant}
                )
            if self.gradient_normalization_contract.variant != "asymmetric_reference":
                raise InvalidGuidanceConfigError(
                    "strict_reference requires gradient_normalization_contract.variant='asymmetric_reference'.",
                    {"variant": self.gradient_normalization_contract.variant}
                )
            if self.weight_provenance != "reference_defaults":
                raise InvalidGuidanceConfigError(
                    "strict_reference requires weight_provenance='reference_defaults'.",
                    {"weight_provenance": self.weight_provenance}
                )

        elif self.objective_mode == "corrected_experimental":
            if self.kl_contract.variant != "log_space_stable":
                raise InvalidGuidanceConfigError(
                    "corrected_experimental requires kl_contract.variant='log_space_stable'.",
                    {"variant": self.kl_contract.variant}
                )
            if self.gradient_normalization_contract.variant != "symmetric_per_tensor":
                raise InvalidGuidanceConfigError(
                    "corrected_experimental requires gradient_normalization_contract.variant='symmetric_per_tensor'.",
                    {"variant": self.gradient_normalization_contract.variant}
                )
            if self.weight_provenance == "reference_defaults":
                raise InvalidGuidanceConfigError(
                    "corrected_experimental mode cannot inherit 'reference_defaults' weights silently. "
                    "Must specify weight_provenance='explicit' or 'provisional_defaults'.",
                    {"weight_provenance": self.weight_provenance}
                )

        return self

    def assert_execution_allowed(self, require_verified_semantics: bool = False) -> None:
        """
        Gating check for future execution paths.
        
        Args:
            require_verified_semantics: If True, raises UnverifiedSemanticsError if any active
                                        contract has unverified training semantics or unvalidated distribution.
        """
        if not require_verified_semantics:
            return

        unverified_reasons = []
        if self.solubility_contract and not self.solubility_contract.checkpoint_training_objective_verified:
            unverified_reasons.append("Solubility checkpoint training objective is unverified.")
        if self.thermostability_contract and not self.thermostability_contract.representation_input_distribution_validated:
            unverified_reasons.append("Thermostability input representation distribution is unvalidated.")

        if unverified_reasons:
            raise UnverifiedSemanticsError(
                f"Execution blocked: unverified semantics detected. {'; '.join(unverified_reasons)}",
                {"reasons": unverified_reasons}
            )

    def to_provenance_dict(self) -> Dict[str, Any]:
        """Serializes complete objective configuration into a deterministic provenance record."""
        return {
            "contract_version": self.contract_version,
            "objective_mode": self.objective_mode,
            "property_mode": self.property_mode,
            "solubility_weight": self.solubility_weight,
            "thermostability_weight": self.thermostability_weight,
            "weight_provenance": self.weight_provenance,
            "is_provisional_weights": self.is_provisional_weights,
            "kl_regularization": {
                "direction": self.kl_contract.direction,
                "variant": self.kl_contract.variant,
                "kl_scale": self.kl_contract.kl_scale,
            },
            "gradient_normalization": {
                "variant": self.gradient_normalization_contract.variant,
                "epsilon_placement": self.gradient_normalization_contract.epsilon_placement,
                "epsilon": self.gradient_normalization_contract.epsilon,
                "gamma": self.gradient_normalization_contract.gamma,
            },
            "solubility": self.solubility_contract.model_dump() if self.solubility_contract else None,
            "thermostability": self.thermostability_contract.model_dump() if self.thermostability_contract else None,
        }

    @classmethod
    def create_strict_reference(
        cls,
        property_mode: PropertyMode = "both",
        kl_scale: float = 0.5,
        step_size: float = 0.5,
        gamma: float = 1.5,
        solubility_checkpoint_path: Optional[str] = None,
        solubility_checkpoint_sha256: Optional[str] = None,
        thermostability_checkpoint_path: Optional[str] = None,
        thermostability_checkpoint_sha256: Optional[str] = None,
    ) -> "DGIFGuidanceObjectiveContract":
        """Factory for faithful strict_reference objective configuration."""
        solu_contract = None
        if property_mode in ("solubility", "both"):
            solu_contract = SolubilityObjectiveContract(
                mode="strict_reference",
                objective_type="bce_with_logits_reference",
                output_dim=2,
                reference_target_values=[1.0, 1.0],
                checkpoint_training_objective_verified=False,
                objective_validation_status="reference_unverified",
                checkpoint_path=solubility_checkpoint_path,
                checkpoint_sha256=solubility_checkpoint_sha256,
            )

        thermo_contract = None
        if property_mode in ("thermostability", "both"):
            thermo_contract = ThermostabilityObjectiveContract(
                mode="strict_reference",
                objective_type="double_sigmoid_bce_reference",
                output_dim=1,
                guidance_representation_type="difference",
                training_representation_type="absolute_pooled",
                representation_input_distribution_validated=False,
                objective_validation_status="reference_unverified",
                checkpoint_path=thermostability_checkpoint_path,
                checkpoint_sha256=thermostability_checkpoint_sha256,
            )

        kl_contract = KLRegularizationContract(
            direction="forward_kl_perturbed_to_unperturbed",
            variant="probability_ratio_reference",
            kl_scale=kl_scale,
        )

        norm_contract = GradientNormalizationContract(
            variant="asymmetric_reference",
            epsilon_placement="asymmetric_k_scalar_v_tensor",
            epsilon=1e-15,
            gamma=gamma,
        )

        solu_w = 3.0 if property_mode in ("solubility", "both") else 0.0
        thermo_w = 1.0 if property_mode in ("thermostability", "both") else 0.0

        return cls(
            objective_mode="strict_reference",
            property_mode=property_mode,
            solubility_contract=solu_contract,
            thermostability_contract=thermo_contract,
            kl_contract=kl_contract,
            gradient_normalization_contract=norm_contract,
            solubility_weight=solu_w,
            thermostability_weight=thermo_w,
            weight_provenance="reference_defaults",
            is_provisional_weights=False,
        )

    @classmethod
    def create_corrected_experimental(
        cls,
        property_mode: PropertyMode = "both",
        solubility_weight: float = 1.0,
        thermostability_weight: float = 1.0,
        weight_provenance: Literal["explicit", "provisional_defaults"] = "provisional_defaults",
        kl_scale: float = 0.5,
        step_size: float = 0.1,
        gamma: float = 1.0,
        epsilon: float = 1e-12,
        solubility_checkpoint_path: Optional[str] = None,
        solubility_checkpoint_sha256: Optional[str] = None,
        thermostability_checkpoint_path: Optional[str] = None,
        thermostability_checkpoint_sha256: Optional[str] = None,
    ) -> "DGIFGuidanceObjectiveContract":
        """Factory for scientifically justified corrected_experimental objective configuration."""
        solu_contract = None
        if property_mode in ("solubility", "both"):
            solu_contract = SolubilityObjectiveContract(
                mode="corrected_experimental",
                objective_type="two_class_cross_entropy",
                output_dim=2,
                target_class=1,
                reference_target_values=None,
                checkpoint_training_objective_verified=False,
                objective_validation_status="unverified",
                checkpoint_path=solubility_checkpoint_path,
                checkpoint_sha256=solubility_checkpoint_sha256,
            )

        thermo_contract = None
        if property_mode in ("thermostability", "both"):
            thermo_contract = ThermostabilityObjectiveContract(
                mode="corrected_experimental",
                objective_type="direct_regression",
                output_dim=1,
                regression_target="ddG",
                ddg_sign_convention="positive_is_stabilizing",
                training_representation_type="absolute_pooled",
                guidance_representation_type="difference",
                representation_input_distribution_validated=False,
                objective_validation_status="unverified",
                checkpoint_path=thermostability_checkpoint_path,
                checkpoint_sha256=thermostability_checkpoint_sha256,
            )

        kl_contract = KLRegularizationContract(
            direction="forward_kl_perturbed_to_unperturbed",
            variant="log_space_stable",
            kl_scale=kl_scale,
        )

        norm_contract = GradientNormalizationContract(
            variant="symmetric_per_tensor",
            epsilon_placement="scalar_norm_symmetric",
            epsilon=epsilon,
            gamma=gamma,
        )

        solu_w = solubility_weight if property_mode in ("solubility", "both") else 0.0
        thermo_w = thermostability_weight if property_mode in ("thermostability", "both") else 0.0

        return cls(
            objective_mode="corrected_experimental",
            property_mode=property_mode,
            solubility_contract=solu_contract,
            thermostability_contract=thermo_contract,
            kl_contract=kl_contract,
            gradient_normalization_contract=norm_contract,
            solubility_weight=solu_w,
            thermostability_weight=thermo_w,
            weight_provenance=weight_provenance,
            is_provisional_weights=(weight_provenance == "provisional_defaults"),
        )


class DGIFObjectiveTelemetry(BaseModel):
    """
    Data structure defining the multi-property objective telemetry contract.
    
    Provides auditable, independent observations of individual loss components,
    gradient norms, gradient similarity, and numerical validity without fabricating values.
    """
    solubility_loss: Optional[float] = Field(
        None,
        description="Observed solubility loss for current iteration"
    )
    thermostability_loss: Optional[float] = Field(
        None,
        description="Observed thermostability loss for current iteration"
    )
    kl_loss: Optional[float] = Field(
        None,
        description="Observed Kullback-Leibler divergence regularizer loss"
    )
    total_weighted_loss: Optional[float] = Field(
        None,
        description="Combined total guidance loss"
    )
    solubility_grad_norm: Optional[float] = Field(
        None,
        description="L2 / Frobenius norm of the solubility loss gradient w.r.t. KV cache"
    )
    thermostability_grad_norm: Optional[float] = Field(
        None,
        description="L2 / Frobenius norm of the thermostability loss gradient w.r.t. KV cache"
    )
    grad_cosine_similarity: Optional[float] = Field(
        None,
        description="Cosine similarity between solubility and thermostability gradients"
    )
    active_weights: Dict[str, float] = Field(
        default_factory=dict,
        description="Guidance weights applied during telemetry observation"
    )
    numerical_validity_status: Literal["valid", "nan_detected", "inf_detected", "loss_floor_reached", "uninitialized"] = Field(
        "uninitialized",
        description="Health and numerical validity status of the observed step"
    )
    provenance_details: Dict[str, Any] = Field(
        default_factory=dict,
        description="Associated checkpoint metadata, contract version, and step indices"
    )

    @model_validator(mode="after")
    def validate_telemetry_floats(self) -> "DGIFObjectiveTelemetry":
        """Ensures all present numerical telemetry values are finite unless explicitly marked invalid."""
        numeric_fields = [
            ("solubility_loss", self.solubility_loss),
            ("thermostability_loss", self.thermostability_loss),
            ("kl_loss", self.kl_loss),
            ("total_weighted_loss", self.total_weighted_loss),
            ("solubility_grad_norm", self.solubility_grad_norm),
            ("thermostability_grad_norm", self.thermostability_grad_norm),
            ("grad_cosine_similarity", self.grad_cosine_similarity),
        ]
        has_non_finite = False
        for name, val in numeric_fields:
            if val is not None:
                if not math.isfinite(val):
                    has_non_finite = True
                    break

        if has_non_finite and self.numerical_validity_status not in ("nan_detected", "inf_detected"):
            raise ValueError(
                "Non-finite telemetry values detected without numerical_validity_status set to 'nan_detected' or 'inf_detected'."
            )

        return self
