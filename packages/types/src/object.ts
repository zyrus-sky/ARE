/**
 * Research Objects (Foundry-style layer) — implementation_plan.md §5.
 * Python mirror: services/common/are_types/objects.py
 */

import type { DataTypeName } from './data';

export const CORE_OBJECT_TYPES = [
  'Place',
  'Site',
  'Facility',
  'Organization',
  'Product',
  'Person',
  'Document',
  'Dataset',
  'Study',
  'Sample',
  'Structure',
  'CelestialObject',
] as const;

export type CoreObjectType = (typeof CORE_OBJECT_TYPES)[number];

export type PropertyType = DataTypeName | 'string' | 'number' | 'boolean' | 'date' | 'url';

export interface ObjectTypeDef {
  name: string;
  label: string;
  icon?: string;
  properties: { name: string; type: PropertyType; doc?: string }[];
  links: { name: string; to_type: string; cardinality: 'one' | 'many' }[];
  /** 'core' or the plugin id that declared it */
  declared_by: string;
}

export interface Provenance {
  kind: 'user' | 'block_run' | 'connector' | 'import';
  run_id?: string;
  block_id?: string;
  source?: string;
  at: string;
}

export interface PropertyValue {
  value: unknown;
  provenance: Provenance;
}

export interface ResearchObject {
  id: string;
  type: string;
  label: string;
  properties: Record<string, PropertyValue>;
  created_at: string;
}

export interface ObjectLink {
  id: string;
  /** e.g. "manufactured_by", "located_at", "derived_from" */
  type: string;
  from: string;
  to: string;
  provenance: Provenance;
}
