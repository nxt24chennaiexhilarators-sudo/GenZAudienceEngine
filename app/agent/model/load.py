from strands.models.bedrock import BedrockModel


def load_model() -> BedrockModel:
    """Get Bedrock model client using IAM credentials.
    Note: this model (global.anthropic.claude-sonnet-5-5) rejects the `temperature` param
    (deprecated for this model on Bedrock) - run-to-run variance in simulate/validate scores
    is inherent LLM sampling noise and can't be damped via temperature here. See docs/
    one-pager.md limitations.
    """
    return BedrockModel(model_id="global.anthropic.claude-sonnet-5-5")
