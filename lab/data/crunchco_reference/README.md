# CrunchCo — Unified Synthetic Operating Dataset for Fill-Rate Root Cause Analysis

**One company, one connected set of tables.** No previous-version folders, no separate test fixtures, no hidden labels required to work with the data. All information describes a fictional Indian growth-stage healthy-snacking brand from 1 April through 30 September 2026. The data is entirely synthetic, not actual firm or marketplace records.

## What this includes
- 36 sellable SKUs based on 12 physical base-flavour stocks. A 4-pack or 10-pack consumes 4 or 10 base units.
- Shopify, Amazon and Flipkart are **seller-fulfilled consumer orders**; Blinkit and Offline Retail are **retailer purchase orders**.
- Customer/retailer demand, allocations, picks, shipments, invoices, GRN acceptance, warehouse stock, production, transfers, commercial validation and receiving appointments.
- Genuine PO records with vendor, price, SKU and UOM blocking issues included *in the same Trade_POs and Trade_PO_Lines tables*; these blocked POs require no inventory movements because nothing was dispatched.
- Quantity-based, event-supported primary and secondary RCA for individual PO-SKU lines consolidated to the entire PO.

## Start here
1. Open `CrunchCo_RCA_Explorer.xlsx` for the overview.
2. Open `RCA_Trade_PO_Summary.csv` to locate an affected retailer PO and its primary RCA.
3. Filter `RCA_Trade_PO_Lines.csv` by `po_id` to see every SKU's quantity waterfall.
4. Filter `RCA_Trade_Causes.csv` by `po_id` to see every attributed quantity and evidence reference.
5. Join supporting records in `Trade_PO_Lines`, `Trade_Validation_Events`, `Warehouse_Pick_Dispatch_Events`, `Trade_Receiving_Appointments`, `Trade_Load_Shipment_Links`, `Trade_GRNs`, `Stock_Transfers`, and `Inventory_Ledger`.
6. Use `RCA_Trade_Service_Exceptions.csv` to diagnose appointment and timeliness problems **separately from eventual accepted-fill losses**.

## Unit waterfall
For each trade PO line: `requested = validation_blocked + (eligible - allocated) + (allocated - picked) + (picked - shipped) + (shipped - accepted) + accepted`. Stage quantities partition the shortfall and are not double-counted. Trade accepted fill = GRN accepted / original requested. Dispatch fill = shipped / requested. On-time accepted fill uses GRN posting by promised date and must not be confused with eventual acceptance.

## Evidence and caveats
- Master-data failures with `FAIL_BLOCKING` are genuine blocked closed trade POs. `PAYMENT_ONLY` warnings do not count as fill loss.
- Appointment exceptions are not automatically causes of eventual loss: missed windows may only delay acceptance. Service KPIs and fill are reported independently.
- `related_sto_for_investigation` is an **association only**, never proof of a causal stock-transfer failure. Open STOs have blank actual GI dates and cannot be labeled with a completed-GI duration.
- Stock-transfer minimum-dispatch quantities are optional policies; fast goods issue by itself does not prove an MOQ problem.
- Original warehouse stock-out causes and pick failure records are event-based approximations; causation should be validated with detailed enterprise systems before real deployment.
- Retailer PO shortfall is NOT automatically end-consumer lost sales; no downstream dark-store sell-through is included.
- No LBE/forecast models, DBR/distributor ledger, truck-route optimization, or financial-loss model.
- Dataset is an **internally consistent synthetic simulation**, not evidence about average industry fill-rate levels.

## Keys
- `Trade_POs.po_id` → `Trade_PO_Lines.po_id` → `RCA_Trade_PO_Lines.po_line_id` and `RCA_Trade_Causes.po_line_id`.
- `Trade_PO_Lines.po_line_id` → `Trade_Validation_Events.po_line_id`, `Trade_PO_Commercial_Snapshots.po_line_id`, `Warehouse_Pick_Dispatch_Events.source_line_id`, and `Trade_GRNs.po_line_id`.
- `Trade_Load_Shipment_Links.po_line_id` → `Trade_Receiving_Appointments.appointment_id`.
- `Stock_Transfers.sto_id` ↔ `STO_Dispatch_Consolidation_Events.sto_id`.
- `Customer_Orders.order_id` → `Customer_Lines.order_id` → `RCA_Consumer_Order_Lines.order_line_id`.
- `RCA_Channel_Overview`, `Monthly_Channel_KPIs`, and `RCA_Cause_Pareto` are recalculated from the consolidated population.

`DATA_DICTIONARY.csv` lists every table and its purpose. `DATA_QUALITY_CHECKS.csv` contains reconciliation results.
