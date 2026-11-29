# Build contract

## When a custom brand plugin is allowed
Only if the consultant ticket shows a requirement **not** covered by an existing `fillrate_kit` module.

## Shared modules (toggle via `manifest.yaml`)
- `core_fillrate` — always on
- `trade_po_rca`, `consumer_order_rca`
- `appointments`, `commercial_validation`, `picking_exceptions`
- `sto_transfers`, `expiry_replenishment`, `variant_allocation`
- `otif_service`

## Data rule
Each brand uses **its own** `brands/<id>_<name>/data/` generated from `OperatingProfile`.  
`lab/data/crunchco_reference/` is schema/RCA reference only — never copy as brand production data.
