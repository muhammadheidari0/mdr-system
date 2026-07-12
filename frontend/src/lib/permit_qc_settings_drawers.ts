export function renderTemplateEditorDrawerHtml(): string {
  return `
    <div id="pqc-template-editor-drawer" class="permit-qc-check-drawer permit-qc-side-drawer--right" hidden>
      <div class="permit-qc-check-drawer-backdrop" data-pqc-template-action="close-template-drawer"></div>
      <aside class="permit-qc-check-drawer-panel" role="dialog" aria-modal="true" aria-labelledby="pqc-template-editor-drawer-title">
        <div class="permit-qc-check-drawer-header">
          <div>
            <h3 id="pqc-template-editor-drawer-title">مشخصات Template</h3>
            <p>Template ساختار کنترل را تعریف می‌کند؛ محدوده استفاده در قوانین انتساب مشخص می‌شود.</p>
          </div>
          <button type="button" class="btn-archive-icon" data-pqc-template-action="close-template-drawer" aria-label="بستن">
            <span class="material-icons-round">close</span>
          </button>
        </div>

        <div class="permit-qc-check-drawer-section">
          <input id="pqc-template-id" class="module-crud-input permit-qc-advanced-field" type="number" min="1" placeholder="Template ID">
          <div class="permit-qc-section-label">اطلاعات اصلی</div>
          <div class="permit-qc-template-form-grid">
            <input id="pqc-template-name" class="module-crud-input" placeholder="نام الگو">
            <select id="pqc-template-topic-category" class="module-crud-select"><option value="">رسته</option></select>
            <select id="pqc-template-topic" class="module-crud-select"><option value="">موضوع</option></select>
            <label class="permit-qc-inline-check permit-qc-advanced-field"><input id="pqc-template-active" type="checkbox" checked> فعال</label>
            <label class="permit-qc-inline-check permit-qc-advanced-field"><input id="pqc-template-default" type="checkbox"> پیش‌فرض</label>
          </div>
          <div class="permit-qc-section-label permit-qc-advanced-field">توضیحات</div>
          <textarea id="pqc-template-description" class="module-crud-textarea permit-qc-full-field permit-qc-advanced-field" rows="3" placeholder="شرح اختیاری Template"></textarea>
          <div class="permit-qc-section-label permit-qc-advanced-field">Advanced</div>
          <p class="permit-qc-muted-text permit-qc-advanced-field">کد Template توسط سیستم ساخته می‌شود و در جدول با فعال کردن Advanced IDs قابل مشاهده است.</p>
          <input id="pqc-template-code" type="hidden">
          <input id="pqc-template-project" type="hidden">
          <input id="pqc-template-discipline" type="hidden">
          <div class="module-crud-form-actions">
            <button type="button" class="btn btn-primary" data-pqc-template-action="save-template">ذخیره Template</button>
            <button type="button" class="btn btn-secondary" data-pqc-template-action="activate-template">اعمال وضعیت</button>
            <button type="button" class="btn btn-secondary" data-pqc-template-action="reset-template-form">لغو تغییرات</button>
          </div>
        </div>

        <div class="permit-qc-check-drawer-section">
          <div class="permit-qc-editor-card-head">
            <h4>محدوده کاربرد این الگو</h4>
            <button type="button" class="btn-archive-icon" data-pqc-template-action="new-template-assignment">انتساب جدید</button>
          </div>
          <p class="permit-qc-muted-text">اگر برای Template انتساب تعریف شود، فقط در محدوده همان انتساب قابل استفاده است. اگر برای محدوده انتخابی انتساب فعالی تعریف نشده باشد، محدوده استفاده از روی فیلدهای خود Template کنترل می‌شود. فیلد خالی در انتساب یعنی «همه» فقط برای همان فیلد.</p>
          <input id="pqc-template-assignment-id" class="module-crud-input permit-qc-advanced-field" type="number" min="1" placeholder="Rule ID">
          <div id="pqc-template-assignment-topic-badge" class="permit-qc-contract-summary is-wide">
            <span>رسته و موضوع Template بعد از انتخاب الگو نمایش داده می‌شود.</span>
          </div>
          <div class="permit-qc-template-form-grid">
            <select id="pqc-template-assignment-project" class="module-crud-select"><option value="">همه پروژه‌ها</option></select>
            <select id="pqc-template-assignment-discipline" class="module-crud-select"><option value="">همه دیسیپلین‌ها</option></select>
            <select id="pqc-template-assignment-contractor-org-id" class="module-crud-select"><option value="">همه پیمانکارها</option></select>
            <select id="pqc-template-assignment-contract-id" class="module-crud-select"><option value="">همه قراردادها</option></select>
            <select id="pqc-template-assignment-work-package" class="module-crud-select"><option value="">همه پکیج‌های کاری</option></select>
            <input id="pqc-template-assignment-priority" class="module-crud-input" type="number" value="100" placeholder="Priority">
            <label class="permit-qc-inline-check"><input id="pqc-template-assignment-active" type="checkbox" checked> فعال</label>
          </div>
          <div class="module-crud-form-actions">
            <button type="button" class="btn btn-secondary" data-pqc-template-action="preview-template-assignment">Preview Rule</button>
            <button type="button" class="btn btn-primary" data-pqc-template-action="save-template-assignment">ذخیره انتساب این الگو</button>
          </div>
          <div id="pqc-template-assignment-preview" class="permit-qc-empty"></div>
          <div id="pqc-template-drawer-assignment-list" class="permit-qc-template-list"></div>
        </div>
      </aside>
    </div>
  `;
}

export function renderTopicDrawerHtml(): string {
  return `
    <div id="pqc-topic-drawer" class="permit-qc-check-drawer permit-qc-side-drawer--right" hidden>
      <div class="permit-qc-check-drawer-backdrop" data-pqc-template-action="close-topic-drawer"></div>
      <aside class="permit-qc-check-drawer-panel" role="dialog" aria-modal="true" aria-labelledby="pqc-topic-drawer-title">
        <div class="permit-qc-check-drawer-header">
          <div>
            <h3 id="pqc-topic-drawer-title">رسته و موضوعات پرمیت</h3>
            <p>رسته مثل «ابنیه» و موضوع مثل «دیوار» تعریف می‌شود. کدها توسط سیستم ساخته می‌شوند.</p>
          </div>
          <button type="button" class="btn-archive-icon" data-pqc-template-action="close-topic-drawer" aria-label="بستن">
            <span class="material-icons-round">close</span>
          </button>
        </div>

        <div class="permit-qc-check-drawer-tabs permit-qc-topic-drawer-tabs">
          <button type="button" class="permit-qc-check-drawer-tab is-active" data-pqc-template-action="switch-topic-drawer-mode" data-pqc-topic-mode="category">رسته جدید</button>
          <button type="button" class="permit-qc-check-drawer-tab" data-pqc-template-action="switch-topic-drawer-mode" data-pqc-topic-mode="topic">موضوع جدید</button>
        </div>

        <div data-pqc-topic-mode-panel="category">
          <div class="permit-qc-check-drawer-section">
            <div class="permit-qc-editor-card-head">
              <h4>تعریف رسته</h4>
              <button type="button" class="btn-archive-icon" data-pqc-template-action="new-topic-category">رسته جدید</button>
            </div>
            <p class="permit-qc-muted-text">فقط عنوان رسته را وارد کنید؛ کد رسته توسط سیستم ساخته می‌شود.</p>
            <div class="permit-qc-template-form-grid">
              <input id="pqc-topic-category-title" class="module-crud-input" placeholder="عنوان رسته، مثل ابنیه">
              <label class="permit-qc-inline-check"><input id="pqc-topic-category-active" type="checkbox" checked> فعال</label>
              <input id="pqc-topic-category-code-only" class="module-crud-input permit-qc-advanced-field" placeholder="کد رسته">
            </div>
            <div class="module-crud-form-actions">
              <button type="button" class="btn btn-primary" data-pqc-template-action="save-topic-category">ذخیره رسته</button>
            </div>
          </div>

          <div class="permit-qc-check-drawer-section">
            <h4>رسته‌های تعریف‌شده</h4>
            <div id="pqc-topic-category-list" class="permit-qc-template-list"></div>
          </div>
        </div>

        <div data-pqc-topic-mode-panel="topic" hidden>
          <div class="permit-qc-check-drawer-section">
            <div class="permit-qc-editor-card-head">
              <h4>تعریف / ویرایش موضوع</h4>
              <button type="button" class="btn-archive-icon" data-pqc-template-action="new-topic">موضوع جدید</button>
            </div>
            <p class="permit-qc-muted-text">ابتدا رسته را انتخاب کنید، بعد عنوان موضوع را وارد کنید. موضوع بدون رسته ذخیره نمی‌شود.</p>
            <input id="pqc-topic-id" class="module-crud-input permit-qc-advanced-field" type="number" min="1" placeholder="Topic ID">
            <div class="permit-qc-template-form-grid">
              <select id="pqc-topic-category-select" class="module-crud-select"><option value="">انتخاب رسته</option></select>
              <input id="pqc-topic-label" class="module-crud-input" placeholder="موضوع، مثل دیوار">
              <input id="pqc-topic-description" class="module-crud-input" placeholder="شرح">
              <input id="pqc-topic-sort" class="module-crud-input" type="number" value="0" placeholder="ترتیب">
              <label class="permit-qc-inline-check"><input id="pqc-topic-active" type="checkbox" checked> فعال</label>
              <input id="pqc-topic-category-label" type="hidden" list="pqc-topic-category-label-options">
              <datalist id="pqc-topic-category-label-options"></datalist>
              <input id="pqc-topic-category-code" class="module-crud-input permit-qc-advanced-field" list="pqc-topic-category-options" placeholder="کد رسته">
              <datalist id="pqc-topic-category-options"></datalist>
              <input id="pqc-topic-code" class="module-crud-input permit-qc-advanced-field" placeholder="کد موضوع">
            </div>
            <div class="module-crud-form-actions">
              <button type="button" class="btn btn-primary" data-pqc-template-action="save-topic">ذخیره موضوع</button>
            </div>
          </div>

          <div class="permit-qc-check-drawer-section">
            <h4>موضوعات تعریف‌شده</h4>
            <div id="pqc-topic-list" class="permit-qc-template-list"></div>
          </div>
        </div>
      </aside>
    </div>
  `;
}

export function renderCheckDrawerShellHtml(): string {
  return `
    <div id="pqc-check-drawer" class="permit-qc-check-drawer" hidden>
      <div class="permit-qc-check-drawer-backdrop" data-pqc-template-action="close-check-drawer"></div>
      <aside class="permit-qc-check-drawer-panel" role="dialog" aria-modal="true" aria-labelledby="pqc-check-drawer-title">
        <div class="permit-qc-check-drawer-header">
          <div>
            <h3 id="pqc-check-drawer-title">افزودن آیتم کنترلی</h3>
            <p id="pqc-check-drawer-subtitle"></p>
          </div>
          <button type="button" class="btn-archive-icon" data-pqc-template-action="close-check-drawer" aria-label="بستن">
            <span class="material-icons-round">close</span>
          </button>
        </div>

        <div class="permit-qc-check-drawer-tabs" role="tablist">
          <button type="button" class="permit-qc-check-drawer-tab is-active" data-pqc-template-action="switch-check-drawer-mode" data-pqc-check-drawer-mode="catalog">انتخاب از بانک آیتم‌ها</button>
          <button type="button" class="permit-qc-check-drawer-tab" data-pqc-template-action="switch-check-drawer-mode" data-pqc-check-drawer-mode="quick">ساخت آیتم جدید</button>
        </div>

        <div class="permit-qc-check-drawer-section" data-pqc-check-drawer-panel="catalog">
          <div class="permit-qc-check-drawer-filters">
            <input id="pqc-check-drawer-search" class="module-crud-input" placeholder="جستجوی کد یا عنوان آیتم">
            <select id="pqc-check-drawer-topic-category-filter" class="module-crud-select"><option value="">همه رسته‌ها</option></select>
            <select id="pqc-check-drawer-topic-filter" class="module-crud-select"><option value="">همه موضوع‌ها</option></select>
            <select id="pqc-check-drawer-type-filter" class="module-crud-select">
              <option value="">همه نوع‌ها</option>
              <option value="BOOLEAN">بله/خیر</option>
              <option value="TEXT">متن</option>
              <option value="NUMBER">عدد</option>
              <option value="DATE">تاریخ</option>
            </select>
          </div>
          <div id="pqc-check-drawer-catalog" class="permit-qc-control-picker-list"></div>
          <div id="pqc-check-drawer-selection" class="permit-qc-control-picker-selection"></div>
          <div class="module-crud-form-actions">
            <button id="pqc-check-drawer-add-selected" type="button" class="btn btn-primary" data-pqc-template-action="add-drawer-control-item" disabled>افزودن به ایستگاه</button>
          </div>
        </div>

        <div class="permit-qc-check-drawer-section" data-pqc-check-drawer-panel="quick">
          <h4>ساخت سریع آیتم جدید</h4>
          <div class="permit-qc-template-form-grid">
            <input id="pqc-check-drawer-quick-label" class="module-crud-input" placeholder="عنوان آیتم کنترلی">
            <select id="pqc-check-drawer-quick-type" class="module-crud-select">
              <option value="BOOLEAN">بله/خیر</option>
              <option value="TEXT">متن</option>
              <option value="NUMBER">عدد</option>
              <option value="DATE">تاریخ</option>
            </select>
            <select id="pqc-check-drawer-quick-topic-category" class="module-crud-select"><option value="">رسته</option></select>
            <select id="pqc-check-drawer-quick-topic" class="module-crud-select"><option value="">موضوع</option></select>
            <label class="permit-qc-inline-check"><input id="pqc-check-drawer-quick-required" type="checkbox" checked> اجباری</label>
            <input id="pqc-check-drawer-quick-code" class="module-crud-input permit-qc-advanced-field" placeholder="کد آیتم">
          </div>
          <div class="module-crud-form-actions">
            <button type="button" class="btn btn-secondary" data-pqc-template-action="quick-create-control-item">ذخیره در کاتالوگ و افزودن به ایستگاه</button>
          </div>
        </div>
      </aside>
    </div>
  `;
}
