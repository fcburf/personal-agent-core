"""Connect purchase filtering without replacing the team's purchase-node implementation."""
from copy import deepcopy
from functools import wraps
import os


def install_purchase_filter():
    # Must run before graph_core registers this function in its graph.
    import purchase_nodes
    original = purchase_nodes.purchase_advisor_node
    if getattr(original, '_purchase_filter_connected', False):
        return

    @wraps(original)
    def filtered_purchase_advisor(state):
        from purchase_candidate_filter import candidate_pool
        ctx = deepcopy(state.get('context_data') or {})
        from state import get_last_user_message
        message = get_last_user_message(state)
        ctx['_purchase_request_text']=message
        from purchase_catalog_data import attach_purchase_catalog
        ctx = attach_purchase_catalog(ctx,force=True)
        products = ctx.get('products') or []
        # Do not discard fallback alternatives before the advisor checks price/rejections.
        financial_state = dict(state, context_data=ctx)
        result = original(financial_state)
        # Keep the same financial context available for Critic and image cards.
        if isinstance(result, dict):
            result = dict(result)
            result.setdefault('context_data', ctx)
        return result

    filtered_purchase_advisor._purchase_filter_connected = True
    purchase_nodes.purchase_advisor_node = filtered_purchase_advisor
