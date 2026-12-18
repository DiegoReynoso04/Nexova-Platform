"""Recepción de RFPs (Hito 9, SPECS Parte M): tickets, subida de PDF y consulta.

La API solo guarda, encola y lee. El grafo de agentes vive en `data/pipelines/rfp_intake`
y lo ejecuta el worker de la cola (`services/task_queue`).
"""
