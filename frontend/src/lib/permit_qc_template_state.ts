export const TEMPLATE_STATE: {
  rows: Record<string, unknown>[];
  topics: Record<string, unknown>[];
  controlItems: Record<string, unknown>[];
  documentCatalog: Record<string, unknown>[];
  assignments: Record<string, unknown>[];
  catalog: Record<string, unknown>;
  selectedTemplateId: number;
  selectedStationId: number;
  checkDrawerTemplateId: number;
  checkDrawerStationId: number;
  checkDrawerControlItemId: number;
  lastAddedCheckKey: string;
  wizardStep: string;
  advanced: boolean;
  templateSearch: string;
  templateCategoryFilter: string;
  templateTopicFilter: string;
  templateProjectFilter: string;
  templateDisciplineFilter: string;
  templateContractorFilter: string;
  templateContractFilter: string;
  templateWorkPackageFilter: string;
  templateStatusFilter: string;
  templatePriorityFilter: string;
  stationSearch: string;
  stationTemplateFilter: string;
  stationStatusFilter: string;
  stationOrgFilter: string;
  stationEditorOpen: boolean;
  controlItemEditorOpen: boolean;
  controlSearch: string;
  controlTopicFilter: string;
  controlTypeFilter: string;
  controlActiveOnly: boolean;
  documentCatalogSearch: string;
  documentCatalogActiveOnly: boolean;
  checkDrawerMode: string;
  topicDrawerMode: string;
} = {
  rows: [],
  topics: [],
  controlItems: [],
  documentCatalog: [],
  assignments: [],
  catalog: {},
  selectedTemplateId: 0,
  selectedStationId: 0,
  checkDrawerTemplateId: 0,
  checkDrawerStationId: 0,
  checkDrawerControlItemId: 0,
  lastAddedCheckKey: "",
  wizardStep: "template",
  advanced: false,
  templateSearch: "",
  templateCategoryFilter: "",
  templateTopicFilter: "",
  templateProjectFilter: "",
  templateDisciplineFilter: "",
  templateContractorFilter: "",
  templateContractFilter: "",
  templateWorkPackageFilter: "",
  templateStatusFilter: "",
  templatePriorityFilter: "",
  stationSearch: "",
  stationTemplateFilter: "",
  stationStatusFilter: "",
  stationOrgFilter: "",
  stationEditorOpen: false,
  controlItemEditorOpen: false,
  controlSearch: "",
  controlTopicFilter: "",
  controlTypeFilter: "",
  controlActiveOnly: true,
  documentCatalogSearch: "",
  documentCatalogActiveOnly: false,
  checkDrawerMode: "catalog",
  topicDrawerMode: "category",
};
