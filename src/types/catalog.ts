export interface ClubRefItem {
  id: string;
  name?: string;
  slug?: string;
}

export interface ClubPriceInfo {
  hasPrice: boolean;
  minToman: number | null;
  maxToman: number | null;
  label: string;
}

export interface ClubOperatingSlot {
  open: string;
  close: string;
  note?: string;
}

export interface ClubSummary {
  id: string;
  apiId?: string;
  legacyKey: string | null;
  slug: string;
  name: string;
  type: string;
  city: string;
  neighborhood: string;
  shortAddress: string;
  shortDescription: string;
  sports: string[];
  facilities: string[];
  images: string[];
  priceInfo: ClubPriceInfo;
  status: 'published' | 'pending' | 'draft' | 'archived';
  isFeatured: boolean;
}
