Statement to parse: {{ name }} ({{ pages }} pages, {{ lines }} lines).
{% if unread_pages is defined and unread_pages %}
Image-only pages with no extractable text: {{ unread_pages }}.
These pages are invisible to the parser. OCR them before verification.
{% endif %}
{% if others %}
Full statement set (the `stmt` tool argument indexes it):
{{ others }}
{% endif %}
The look tools read the frames in-process. Aim first: grep for labels and
stop words, render the regions they point at, table for the grid. Then
write parser.py and run it.
