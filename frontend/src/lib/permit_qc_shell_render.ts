export type PermitModuleShellText = {
  title: string;
  subtitle: string;
};

export function permitModuleShellText(contractorMode: boolean): PermitModuleShellText {
  return contractorMode
    ? {
        title: "پرمیت + کنترل کیفیت",
        subtitle: "ساخت Draft، انتخاب Template و ارسال پرمیت برای سازمان تاییدکننده.",
      }
    : {
        title: "بررسی و تایید پرمیت‌ها",
        subtitle: "Inbox بررسی پرمیت‌های ارسال‌شده؛ مشخصات پرمیت فقط خواندنی است و کنترل‌ها در ایستگاه‌ها تکمیل می‌شوند.",
      };
}

export function renderPermitModuleShellHtml(key: string): string {
  return `
    <div class="archive-card permit-qc-shell" data-pqc-module="${key}">
      <div class="module-panel-header">
        <h3 class="archive-title">
          <span class="material-icons-round">verified</span>
          پرمیت + کنترل کیفیت
        </h3>
        <p class="archive-subtitle">ثبت، ارسال و بررسی پرمیت‌ها به همراه ایستگاه‌ها و آیتم‌های کنترلی.</p>
      </div>

      <div class="permit-qc-list-toolbar">
        <div class="permit-qc-list-toolbar-main">
          <div class="permit-qc-search-box">
            <span class="material-icons-round">search</span>
            <input id="pqc-filter-search-${key}" class="module-crud-input" type="search" placeholder="جستجو در شماره، عنوان، قرارداد، پکیج کاری...">
          </div>
          <div class="permit-qc-list-actions">
            <button type="button" class="btn btn-primary" data-pqc-action="open-create" data-pqc-module="${key}">
              <span class="material-icons-round">add</span>پرمیت جدید
            </button>
            <button type="button" class="btn-archive-icon" data-pqc-action="refresh" data-pqc-module="${key}" title="به‌روزرسانی">
              <span class="material-icons-round">refresh</span>
            </button>
          </div>
        </div>
        <div class="permit-qc-filter-grid">
          <select id="pqc-filter-status-${key}" class="module-crud-select"></select>
          <select id="pqc-filter-project-${key}" class="module-crud-select"><option value="">Project</option></select>
          <input id="pqc-filter-discipline-${key}" type="hidden" value="">
          <select id="pqc-filter-topic-category-${key}" class="module-crud-select"><option value="">رسته</option></select>
          <select id="pqc-filter-topic-${key}" class="module-crud-select"><option value="">Topic</option></select>
          <select id="pqc-filter-work-package-${key}" class="module-crud-select"><option value="">Work package</option></select>
          <button type="button" class="btn btn-secondary" data-pqc-action="clear-filters" data-pqc-module="${key}">
            <span class="material-icons-round">filter_alt_off</span>پاک کردن
          </button>
        </div>
        <div class="permit-qc-list-meta">
          <span id="pqc-list-count-${key}">0 پرمیت</span>
          <span id="pqc-filter-count-${key}" class="permit-qc-filter-count"></span>
          <span id="pqc-loading-${key}" class="permit-qc-loading" style="display:none;">در حال بارگذاری...</span>
        </div>
      </div>

      <div class="module-crud-table-wrap permit-qc-table-wrap">
        <table class="module-crud-table permit-qc-table">
          <thead>
            <tr>
              <th style="width:54px;">#</th>
              <th style="min-width:260px;">پرمیت</th>
              <th style="min-width:210px;">محدوده</th>
              <th style="min-width:260px;">قرارداد / پکیج</th>
              <th style="width:180px;">وضعیت</th>
              <th style="width:190px;">ایجادکننده</th>
              <th style="width:150px;">تاریخ‌ها</th>
              <th style="width:150px;">پیشرفت</th>
              <th style="width:78px;">عملیات</th>
            </tr>
          </thead>
          <tbody id="pqc-list-body-${key}"></tbody>
        </table>
      </div>

      <div class="permit-qc-pagination" id="pqc-pagination-${key}" style="display:flex;align-items:center;justify-content:space-between;gap:12px;padding:12px 8px;">
        <div id="pqc-pagination-info-${key}" class="permit-qc-pagination-info">صفحه‌ای برای نمایش وجود ندارد</div>
        <div class="permit-qc-pagination-actions" style="display:flex;align-items:center;gap:8px;">
          <button type="button" id="pqc-page-prev-${key}" class="btn btn-secondary" data-pqc-action="page-prev" data-pqc-module="${key}">قبلی</button>
          <select id="pqc-page-size-${key}" class="module-crud-select" data-pqc-module="${key}" style="width:96px;">
            <option value="10">10</option>
            <option value="25" selected>25</option>
            <option value="50">50</option>
            <option value="100">100</option>
          </select>
          <button type="button" id="pqc-page-next-${key}" class="btn btn-secondary" data-pqc-action="page-next" data-pqc-module="${key}">بعدی</button>
        </div>
      </div>

      <div id="pqc-drawer-${key}" class="permit-qc-drawer" data-pqc-module="${key}" hidden>
        <div class="permit-qc-drawer-backdrop" data-pqc-action="close-drawer" data-pqc-module="${key}"></div>
        <aside class="permit-qc-drawer-panel" role="dialog" aria-modal="true" aria-labelledby="pqc-drawer-title-${key}">
          <div class="permit-qc-drawer-header">
            <strong id="pqc-drawer-title-${key}">پرمیت</strong>
            <div class="permit-qc-drawer-actions">
              <button type="button" class="btn btn-secondary" data-pqc-action="open-print" data-pqc-module="${key}">
                <span class="material-icons-round">print</span>چاپ
              </button>
              <button type="button" class="btn btn-secondary" data-pqc-action="close-drawer" data-pqc-module="${key}">بستن</button>
              <button type="button" class="btn btn-primary" data-pqc-action="save-form" data-pqc-module="${key}">ذخیره</button>
            </div>
          </div>

          <div class="permit-qc-drawer-body">
            <input id="pqc-form-id-${key}" type="hidden" value="">
            <input id="pqc-form-template-assignment-${key}" type="hidden" value="">
            <input id="pqc-form-template-real-id-${key}" type="hidden" value="">
            <div class="permit-qc-form-grid">
              <input id="pqc-form-no-${key}" class="module-crud-input" placeholder="شماره پرمیت">
              <input id="pqc-form-title-${key}" class="module-crud-input" placeholder="عنوان">
              <select id="pqc-form-project-${key}" class="module-crud-select"><option value="">Project</option></select>
              <input id="pqc-form-discipline-${key}" type="hidden" value="">
              <input id="pqc-form-date-${key}" class="module-crud-input" type="date">
              <select id="pqc-form-topic-category-${key}" class="module-crud-select"><option value="">رسته</option></select>
              <select id="pqc-form-topic-${key}" class="module-crud-select"><option value="">Topic</option></select>
              <select id="pqc-form-contract-${key}" class="module-crud-select"><option value="">Contract</option></select>
              <select id="pqc-form-work-package-${key}" class="module-crud-select"><option value="">Work package</option></select>
              <select id="pqc-form-template-id-${key}" class="module-crud-select"><option value="">Auto template</option></select>
              <select id="pqc-form-consultant-org-${key}" class="module-crud-select"><option value="">Consultant organization</option></select>
              <input id="pqc-form-contract-number-${key}" class="module-crud-input" placeholder="Contract number" readonly>
              <input id="pqc-form-contract-subject-${key}" class="module-crud-input" placeholder="Contract subject" readonly>
              <input id="pqc-form-contract-block-${key}" class="module-crud-input" placeholder="Contract block" readonly>
              <select id="pqc-form-wall-${key}" class="module-crud-select"><option value="">بلوک / دیوار / محدوده</option></select>
              <select id="pqc-form-floor-${key}" class="module-crud-select"><option value="">طبقه</option></select>
              <input id="pqc-form-elev-start-${key}" class="module-crud-input" placeholder="تراز شروع">
              <input id="pqc-form-elev-end-${key}" class="module-crud-input" placeholder="تراز پایان">
              <textarea id="pqc-form-description-${key}" class="module-crud-textarea" placeholder="شرح"></textarea>
            </div>
            <div class="module-crud-form-actions">
              <button type="button" class="btn btn-secondary" data-pqc-action="preview-assignment" data-pqc-module="${key}">Preview template</button>
              <div id="pqc-assignment-preview-${key}" class="permit-qc-empty"></div>
            </div>

            <div class="permit-qc-detail-grid">
              <div>
                <h4>ایستگاه‌های کنترل</h4>
                <div id="pqc-stations-${key}" class="permit-qc-stations"></div>
              </div>
              <div>
                <h4>پیوست‌ها</h4>
                <div class="permit-qc-attachment-upload">
                  <input id="pqc-attachment-file-${key}" type="file">
                  <button type="button" class="btn btn-secondary" data-pqc-action="upload-attachment" data-pqc-module="${key}">بارگذاری</button>
                </div>
                <div id="pqc-attachments-${key}" class="permit-qc-attachments"></div>
                <h4>گردش وضعیت</h4>
                <div id="pqc-timeline-${key}" class="permit-qc-timeline"></div>
              </div>
            </div>
          </div>
        </aside>
      </div>

      <div id="pqc-print-preview-modal-${key}" class="am-modal-overlay pqc-print-preview-modal" data-pqc-module="${key}" aria-hidden="true" style="display:none;">
        <div class="am-modal-box pqc-print-preview-box" role="dialog" aria-modal="true" aria-labelledby="pqc-print-preview-title-${key}">
          <div class="pqc-print-preview-header">
            <div>
              <h3 id="pqc-print-preview-title-${key}">پیش‌نمایش چاپ پرمیت</h3>
              <div id="pqc-print-preview-meta-${key}" class="pqc-print-preview-meta">-</div>
            </div>
            <button type="button" class="btn-archive-icon" data-pqc-action="close-print-preview" data-pqc-module="${key}" aria-label="بستن پیش‌نمایش">
              <span class="material-icons-round">close</span>
            </button>
          </div>
          <div class="pqc-print-preview-toolbar">
            <button type="button" class="btn btn-primary" data-pqc-action="print-preview-print" data-pqc-module="${key}">
              <span class="material-icons-round">print</span>چاپ / ذخیره PDF
            </button>
            <button type="button" class="btn btn-secondary" data-pqc-action="print-preview-download" data-pqc-module="${key}">
              <span class="material-icons-round">download</span>دانلود HTML
            </button>
          </div>
          <div id="pqc-print-preview-body-${key}" class="pqc-print-preview-body"></div>
        </div>
      </div>
    </div>
  `;
}
