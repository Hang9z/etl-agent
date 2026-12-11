import type { DesignSession, Preparation } from "../api/client";

export type ExtendedDesignSession = DesignSession & {
  created_at?: string;
  updated_at?: string;
  source_connection_id?: number;
  target_connection_id?: number;
};

export type ExtendedPreparation = Preparation & {
  policy_rules?: string[];
  expires_at?: string;
  created_at?: string;
  updated_at?: string;
};

export function hasRole(roles: string[], target: string): boolean {
  return roles.includes(target);
}

export function hasAnyRole(roles: string[], targets: string[]): boolean {
  return targets.some((t) => roles.includes(t));
}
