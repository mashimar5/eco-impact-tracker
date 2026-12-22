-- PLM database (source system 1).
-- Only the PLM service connects to this database. The tracker reads it over HTTP.

CREATE TABLE parts (
    part_number      text PRIMARY KEY,
    description      text        NOT NULL,
    current_revision text        NOT NULL CHECK (current_revision ~ '^[A-Z]$'),
    lifecycle_state  text        NOT NULL CHECK (lifecycle_state IN ('prototype', 'production', 'end_of_life', 'obsolete')),
    unit_cost        numeric(12, 4) NOT NULL CHECK (unit_cost >= 0)   -- standard cost
);

-- One row per child on a given revision of a parent. Children are revision-agnostic:
-- a BOM consumes "the current revision" of each child, as most PLM systems model it.
-- Old parent revisions keep their lines for history.
CREATE TABLE bom_lines (
    parent_part     text    NOT NULL REFERENCES parts (part_number),
    parent_revision text    NOT NULL,
    child_part      text    NOT NULL REFERENCES parts (part_number),
    quantity        numeric(12, 3) NOT NULL CHECK (quantity > 0),
    PRIMARY KEY (parent_part, parent_revision, child_part),
    CHECK (parent_part <> child_part)
);
CREATE INDEX bom_lines_child_idx ON bom_lines (child_part);

CREATE TABLE ecos (
    eco_number        text PRIMARY KEY,
    title             text NOT NULL,
    status            text NOT NULL CHECK (status IN ('draft', 'in_review', 'released', 'closed', 'cancelled')),
    originator        text NOT NULL,
    created_date      date NOT NULL,
    released_date     date,
    effectivity_type  text NOT NULL CHECK (effectivity_type IN ('date', 'serial')),
    effectivity_value text NOT NULL,          -- ISO date, or the first serial number at the new revision
    description       text NOT NULL
);

CREATE TABLE eco_affected_items (
    eco_number    text NOT NULL REFERENCES ecos (eco_number),
    part_number   text NOT NULL REFERENCES parts (part_number),
    from_revision text NOT NULL,
    to_revision   text NOT NULL,
    change_type   text NOT NULL CHECK (change_type IN ('revise')),   -- the only type in scope
    CHECK (from_revision <> to_revision),
    PRIMARY KEY (eco_number, part_number)
);
