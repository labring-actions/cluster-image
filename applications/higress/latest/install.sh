#!/bin/bash

NAME="${NAME:-higress}"
NAMESPACE="${NAMESPACE:-higress-system}"
HELM_OPTS="${HELM_OPTS:-}"

helm upgrade --install "$NAME" -n "$NAMESPACE" charts/higress --create-namespace --render-subchart-notes ${HELM_OPTS}
