-- ERP (source system 2). Lives in the erp database, schema erp.
-- The tracker only reads these tables. No foreign keys point at PLM: the systems are separate,
-- and part numbers are matched by value, as they would be in a real integration.

CREATE SCHEMA erp;

CREATE TABLE erp.inventory (
    part_number      text NOT NULL,
    revision         text NOT NULL,
    location         text NOT NULL,                 -- site-area-bin, e.g. FRM-STK-A04
    quantity_on_hand numeric(12, 2) NOT NULL CHECK (quantity_on_hand >= 0),
    unit_cost        numeric(12, 4) NOT NULL CHECK (unit_cost >= 0),
    PRIMARY KEY (part_number, revision, location)
);

CREATE TABLE erp.purchase_orders (
    po_number  text PRIMARY KEY,
    supplier   text NOT NULL,
    status     text NOT NULL CHECK (status IN ('open', 'closed', 'cancelled')),
    order_date date NOT NULL
);

CREATE TABLE erp.po_lines (
    po_number     text    NOT NULL REFERENCES erp.purchase_orders (po_number),
    line_number   integer NOT NULL,
    part_number   text    NOT NULL,
    revision      text    NOT NULL,
    quantity      numeric(12, 2) NOT NULL CHECK (quantity > 0),     -- open quantity
    unit_price    numeric(12, 4) NOT NULL CHECK (unit_price >= 0),
    promised_date date    NOT NULL,
    status        text    NOT NULL CHECK (status IN ('open', 'received', 'cancelled')),
    created_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (po_number, line_number)
);
CREATE INDEX po_lines_part_rev_idx ON erp.po_lines (part_number, revision) WHERE status = 'open';

CREATE TABLE erp.work_orders (
    wo_number     text    PRIMARY KEY,
    parent_part   text    NOT NULL,                 -- the assembly being built
    quantity      integer NOT NULL CHECK (quantity > 0),
    planned_start date    NOT NULL,
    status        text    NOT NULL CHECK (status IN ('planned', 'released', 'in_process', 'complete', 'closed'))
);
CREATE INDEX work_orders_parent_idx ON erp.work_orders (parent_part);
