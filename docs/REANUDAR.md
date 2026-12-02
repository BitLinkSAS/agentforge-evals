# Punto de reanudación antes del reinicio

El repositorio de trabajo está en `E:\eval-MA\evals Bitlink agents`, rama `main`. La base consolidada corresponde al commit `da06d3a`. Este punto guarda el trabajo posterior de validación. El usuario quiere validar el servicio varias veces en esta carpeta y autorizar expresamente cualquier traslado a `E:\Trabajo\agentforge-fork`.

## Último estado comprobado

- Pasaron 29 pruebas. Una prueba de compatibilidad quedó omitida porque requiere el SDK opcional de AgentEvals.
- La API recibió 144 solicitudes para 120 ejecuciones sintéticas con 6 clientes y 2 workers. Los 24 reintentos conservaron su identidad. Se midieron 13,88 ms de p50 y 204,01 ms de p95 en recepción HTTP local.
- La restauración recuperó los bytes originales de 121 históricos y reanudó el único trabajo que estaba pendiente. El ensayo se repite con [validate_load.py](../scripts/validate_load.py).
- El validador contrastó los cuerpos de anotación con los esquemas fijados de Opik y Phoenix. Se aceptaron dos cuerpos de Opik y tres de Phoenix. Opik omitió un resultado sin puntuación. Los clones para repetir la comprobación están en `E:\eval-MA\referencias`.
- Se incorporaron la [copia de seguridad](../src/eval_ma/backup.py), la [exportación de veredictos por organización](../scripts/export_ratings.py) y la [calibración contra etiquetas adjudicadas](../src/eval_ma/calibration.py). El ensayo del juez usó datos sintéticos.

## Cómo retomar

Desde PowerShell, con las dependencias de la [guía de uso](../README.md) instaladas, ejecutar lo siguiente para verificar los tres servicios en una base temporal y luego abrir la demo compilada.

```powershell
Set-Location -LiteralPath 'E:\eval-MA\evals Bitlink agents'
python scripts/local.py --smoke
python scripts/local.py --demo --built
```

Abrir [el panel local](http://127.0.0.1:3017). La primera comprobación pendiente es el recorrido en escritorio y móvil. En la última sesión Playwright no pudo iniciar Chromium y el control de Windows se detuvo al no lograr verificar la URL activa de Edge.

Después quedan actualizar y probar Next.js con acceso a paquetes corregidos, comprobar la recepción de anotaciones en instancias reales de Opik y Phoenix, y calibrar el juez con una muestra revisada por expertos. La medición con tráfico del cliente y la conciliación con facturas del proveedor siguen pendientes. El [plan de integración](INTEGRACION-AGENTFORGE.md) recoge los criterios previos al traslado.

## Comprobación posterior al reinicio

La demo compilada volvió a responder por HTTP. La tabla de versiones ahora distingue «Sin revisar» de cero incidentes observados y muestra el número de ejecuciones revisadas. El recorrido del componente React en jsdom pasó por el filtro crítico, el detalle y la descarga mediante el BFF real, y comprobó el SHA-256 del archivo. Se puede repetir con `python scripts/local.py --ui dom`.

La verificación visual en Chromium sigue pendiente. Windows devolvió WinError 5 al iniciar el transporte de Playwright y el navegador integrado estaba indisponible. Con acceso al navegador, ejecutar `python scripts/local.py --ui browser`. La caché npm disponible en esta sesión carece del paquete corregido y Docker Desktop no expuso su motor local.
