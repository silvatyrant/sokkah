{{- define "sokkah.name" -}}
sokkah
{{- end }}

{{- define "sokkah.labels" -}}
app: sokkah
app.kubernetes.io/name: sokkah
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}
