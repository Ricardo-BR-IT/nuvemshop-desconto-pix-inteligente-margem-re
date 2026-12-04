from __future__ import annotations

import decimal
import pytest
from handler import execute_action, handle_webhook

D = decimal.Decimal


def test_execute_action_otimizar_desconto_pix_default() -> None:
    """
    Test #1: Default sample payload for action 'otimizar_desconto_pix'
    Verifies exact numeric/dict invariants and success status.
    """
    payload = {
        "subtotal_carrinho": 320.0,
        "custo_mercadoria": 135.0,
        "mdr_cartao_parcelado_pct": 11.8,
        "taxa_pix_pct": 0.99,
        "margem_minima_alvo_pct": 25.0
    }
    tenant_ctx = {"store_id": "store_123", "access_token": "token_abc"}

    response = execute_action("otimizar_desconto_pix", payload, tenant_ctx)

    assert response["action"] == "otimizar_desconto_pix"
    assert response["status"] == "success"
    assert response["store_id"] == "store_123"
    assert response["api_sync_ready"] is True
    assert "timestamp" in response

    data = response["data"]
    assert data["subtotal"] == 320.0
    assert data["custo_mercadoria"] == 135.0
    assert data["target_floor_met"] is True

    card_scenario = data["card_scenario"]
    assert card_scenario["mdr_pct"] == 11.8
    assert isinstance(card_scenario["net_revenue"], float)
    assert isinstance(card_scenario["contribution_margin"], float)

    pix_opt = data["pix_optimization"]
    assert "max_safe_discount_pct" in pix_opt
    assert "recommended_discount_pct" in pix_opt
    assert "final_pix_price" in pix_opt
    assert "net_revenue" in pix_opt
    assert "margin_gain_vs_card" in pix_opt


def test_execute_action_secondary_actions_b2b_edge_cases() -> None:
    """
    Test #2: Secondary actions 'auditar_carrinho_kit' and 'validar_documento_b2b'
    with realistic B2B edge-case values (e.g., valid CNPJ and cart kit proration).
    """
    tenant_ctx = {"store_id": "store_999", "access_token": ""}

    # 1. Test validar_documento_b2b with a valid CNPJ
    # Valid CNPJ: 04.252.011/0001-10 (cleaned: 04252011000110)
    cnpj_payload = {"document": "04.252.011/0001-10"}
    cnpj_response = execute_action("validar_documento_b2b", cnpj_payload, tenant_ctx)

    assert cnpj_response["action"] == "validar_documento_b2b"
    assert cnpj_response["status"] == "success"
    assert cnpj_response["api_sync_ready"] is False
    
    cnpj_data = cnpj_response["data"]
    assert cnpj_data["cleaned_document"] == "04252011000110"
    assert cnpj_data["document_type"] == "cnpj"
    assert cnpj_data["is_valid"] is True
    assert cnpj_data["b2b_wholesale_eligible"] is True

    # 2. Test auditar_carrinho_kit with items and total discounts
    kit_payload = {
        "items": [
            {"product_id": "prod_a", "name": "Kit A", "price": 100.0, "quantity": 2},
            {"product_id": "prod_b", "name": "Kit B", "price": 200.0, "quantity": 1}
        ],
        "discounts_total": 40.0
    }
    kit_response = execute_action("auditar_carrinho_kit", kit_payload, tenant_ctx)

    assert kit_response["action"] == "auditar_carrinho_kit"
    assert kit_response["status"] == "success"
    
    kit_data = kit_response["data"]
    assert kit_data["total_items"] == 3
    assert kit_data["total_gross"] == 400.0
    assert kit_data["total_discounts_applied"] == 40.0
    assert len(kit_data["prorated_items"]) == 2
    assert kit_data["prorated_items"][0]["fiscal_valid"] is True


def test_handle_webhook_order_event() -> None:
    """
    Test #3: handle_webhook with a realistic Nuvemshop webhook event payload ('order.created')
    verifying handled is True, classification is correct, and execution output matches.
    """
    event_type = "order.created"
    webhook_payload = {
        "id": 12345678,
        "total": 500.0,
        "subtotal": 500.0,
        "currency": "BRL"
    }
    tenant_ctx = {"store_id": "store_nuvem_abc", "access_token": "valid_token_xyz"}

    result = handle_webhook(event_type, webhook_payload, tenant_ctx)

    assert result["handled"] is True
    assert result["event_type"] == "order.created"
    assert result["classification"] == "order_financial_event"
    assert result["store_id"] == "store_nuvem_abc"
    assert "timestamp" in result

    exec_output = result["execution_output"]
    assert exec_output["action"] == "otimizar_desconto_pix"
    assert exec_output["status"] == "success"
    assert exec_output["data"]["subtotal"] == 500.0


def test_boundary_zero_invalid_value_resilience() -> None:
    """
    Test #4: Boundary / zero / invalid value resilience.
    Verifies behavior when subtotal is zero/negative (raises ValueError)
    and unrecognized actions or malformed inputs return sensible fallbacks.
    """
    tenant_ctx = {"store_id": "store_edge"}

    # Zero or negative subtotal should trigger ValueError in otimizar_desconto_pix
    zero_subtotal_payload = {
        "subtotal_carrinho": 0.0,
        "custo_mercadoria": 50.0,
        "mdr_cartao_parcelado_pct": 10.0,
        "taxa_pix_pct": 1.0,
        "margem_minima_alvo_pct": 20.0
    }
    with pytest.raises(ValueError, match="Subtotal must be greater than zero"):
        execute_action("otimizar_desconto_pix", zero_subtotal_payload, tenant_ctx)

    # Invalid numeric type string that cannot be parsed into Decimal should raise ValueError
    invalid_type_payload = {
        "subtotal_carrinho": "not_a_number",
        "custo_mercadoria": 50.0,
        "mdr_cartao_parcelado_pct": 10.0,
        "taxa_pix_pct": 1.0,
        "margem_minima_alvo_pct": 20.0
    }
    with pytest.raises(ValueError, match="Invalid numeric type in payload"):
        execute_action("otimizar_desconto_pix", invalid_type_payload, tenant_ctx)

    # Unrecognized action should return fallback response structure without crashing
    unrecognized_response = execute_action("acao_inexistente", {"foo": "bar"}, tenant_ctx)
    assert unrecognized_response["action"] == "acao_inexistente"
    assert unrecognized_response["status"] == "unrecognized_action_default_fallback"
    assert unrecognized_response["payload_received"] == {"foo": "bar"}

    # Webhook with uninstalled event classification check
    uninstall_result = handle_webhook("app/uninstalled", {}, tenant_ctx)
    assert uninstall_result["handled"] is True
    assert uninstall_result["classification"] == "app_lifecycle_uninstall"
    assert uninstall_result["execution_output"]["status"] == "cleanup_initiated"