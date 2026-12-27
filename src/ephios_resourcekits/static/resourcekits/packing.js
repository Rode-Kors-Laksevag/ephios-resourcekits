jQuery(() => document.querySelectorAll('[data-packing-section]').forEach(section => {
    const equipment = section.querySelector('select[multiple]');
    const filterSelect = select => {
        const chosen = new Set(Array.from(equipment.selectedOptions, option => option.textContent));
        const value = select.value;
        select.groups ??= Array.from(select.querySelectorAll('optgroup'));
        select.groups.forEach(group => chosen.has(group.label) ? select.append(group) : group.remove());
        select.value = value;
        if (select.value !== value) select.closest('[data-formset-form]').querySelector('[data-formset-delete-button]').click();
    };
    const showChosenContents = () => section.querySelectorAll('[data-formset-form]:not([data-formset-form-deleted]) select[name$="-item"]').forEach(filterSelect);
    jQuery(equipment).on('change', showChosenContents);
    jQuery(section).on('prepareNewFormFragment', '[data-formset-form]', event => event.currentTarget.querySelectorAll('select[name$="-item"]').forEach(filterSelect));
    showChosenContents();
}));
