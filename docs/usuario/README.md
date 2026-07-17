# Guia de usuario

Esta carpeta contiene la documentacion publica y operativa vigente del TFG.

> Interfaz principal: el **Centro de Control** (`/control`, puerto 8010, icono
> `V2 00 Centro de Control`) es la UI canonica unica para simulacion y robot
> real seguro. Empieza por
> [36 Centro de Control TFG](36_Centro_Control_TFG.md). El panel `/demo`
> (puerto 8000) descrito en [18 Demo voz simulacion](18_Demo_voz_simulacion.md)
> es un panel HRI avanzado interno, no la interfaz principal.

## Rutas principales

- [10 Ubuntu 22.04 Desktop nativo](10_Ubuntu_22_04_Desktop_nativo.md): maquina nueva, USB, SSH y cold-start.
- [11 Windows WSL2 ROS GUI](11_Windows_WSL2_ROS_GUI.md): ruta legacy/contingencia; el flujo canonico actual es Ubuntu nativo.
- [12 Acceso remoto SSH](12_Acceso_remoto_SSH.md): capa SSH publica y neutra.
- [13 ROS2 Gazebo rosbag](13_ROS2_Gazebo_rosbag.md): uso diario de ROS local en Ubuntu nativo.
- [14 Nav2 y simulacion local](14_Nav2_y_simulacion_local.md): fase 2 de Ubuntu nativo con TurtleBot3 y Nav2.
- [15 Escritorio robotica y laboratorio](15_Escritorio_robotica_y_laboratorio.md): iconos, launchers y modo laboratorio.
- [16 Base fria migracion](16_Base_fria_migracion.md): dos scripts frios y orquestador caliente para Ubuntu nueva.
- [17 Go2 Ethernet descubrimiento](17_Go2_Ethernet_descubrimiento.md): conexion cableada al Go2 y descubrimiento DDS desde Ubuntu.
- [18 Demo voz simulacion](18_Demo_voz_simulacion.md): demo sin robot con panel de voz, RViz2, Gazebo, TurtleBot3, Nav2 e iconos `V2` directos en el escritorio Ubuntu.
- [19 Catalogo acciones HRI](19_Catalogo_acciones_HRI.md): lista auditada de acciones de voz permitidas, seguridad, ejemplos y smokes.
- [20 Go2 laboratorio seguro sin mapa](20_Go2_laboratorio_seguro_sin_mapa.md): uso del Go2 real sin mapa, con voz bloqueada para movimiento y observabilidad/camara.
- [21 Contratos, mocks y robot real](21_Contratos_mocks_y_robot_real.md): frontera sim-to-real, contratos ROS, mocks, interfaces reales observadas y plan de micro-movimientos.
- [22 Asistente proactivo y grafo HRI](22_Asistente_proactivo_y_grafo_HRI.md): nuevo enfoque generalista, grafo cerrado de dialogo, affordances por objeto y orquestador sin modelo real.
- [23 Roadmap final asistente laboratorio](23_Roadmap_final_asistente_laboratorio.md): plan completo por fases hasta el sistema HRI profesional, usable y portable a robot real.
- [24 TTS asistente laboratorio](24_TTS_asistente_laboratorio.md): Piper local, fallback textual, endpoints y validacion de salida hablada.
- [25 Reencuadre formal TFG HRI](25_Reencuadre_formal_TFG_HRI.md): resumen tecnico, argumentario y arquitectura del nuevo enfoque generalista.
- [26 Kit portable y pruebas laboratorio](26_Kit_portable_y_pruebas_laboratorio.md): objetos fisicos simples, secuencia de pruebas reales y frontera segura antes de micro-movimiento.
- [27 Evaluacion lenguaje no experto](27_Evaluacion_lenguaje_no_experto.md): corpus offline de parafrasis, metricas y gate del router cerrado sin LLM.
- [28 Release HRI offline](28_Release_HRI_offline.md): un unico gate sin robot ni GUI con logs y evidencia JSON/TXT antes de lanzar ROS.
- [29 Evidencia presencial gates Go2](29_Evidencia_gates_Go2.md): registro append-only de pruebas fisicas sin habilitar publishers ni movimiento.
- [30 Protocolo parada fisica Go2](30_Protocolo_parada_fisica_Go2.md): checklist de tres capas antes de implementar micro-movimientos reales.
- [31 Informe readiness Go2](31_Informe_readiness_Go2.md): resumen integrado de contratos, gates, parada, sesiones y bloqueo de movimiento.
- [32 Evaluacion usuarios no expertos](32_Evaluacion_usuarios_no_expertos.md): protocolo, pauta y metricas para probar usabilidad HRI sin exigir robot fisico.
- [33 Auditoria manual simulacion HRI](33_Auditoria_manual_simulacion_HRI.md): recorrido guiado para arrancar, observar y probar manualmente voz, Gazebo, RViz2, Nav2, seguridad y mocks sin robot fisico.
- [34 Plan desarrollo final asistente HRI](34_Plan_desarrollo_final_asistente_HRI.md): fases completas hasta simulacion, Go2 seguro, micro-movimiento, navegacion real, vision, D1 y perfil full-lab.
- [35 Baseline y regresion HRI](35_Baseline_y_regresion_HRI.md): base estable sin robot, checklist rapida, smokes profundos y politica de no mezclar simulacion con robot real.
- [36 Centro de Control TFG](36_Centro_Control_TFG.md): entrada grafica unica para simulacion, robot real seguro, visualizadores nativos, panel tecnico y evidencias.
- [37 Supergrafo HRI y utilidades de simulacion](37_Supergrafo_HRI_y_utilidades_simulacion.md): explicacion presentable del nuevo enfoque, arquitectura HRI + Control Center, APIs, acciones, objetos y movimientos.

## Entrega tecnica

- [Indice memoria TFG HRI](../entrega/00_Indice_memoria_TFG_HRI.md): estructura propuesta de memoria.
- [Contribuciones y evidencias](../entrega/01_Contribuciones_y_evidencias.md): tabla claim -> evidencia -> validacion.
- [Guia de exposicion tecnica](../entrega/02_Guia_exposicion_tecnica.md): discurso tecnico y limitaciones honestas.
- [Diagramas arquitectura HRI](../entrega/03_Diagramas_arquitectura_HRI.md): flujo HRI, estados, frontera sim-to-real e inteligencia controlada.
- [Cierre simulacion sin robot](../entrega/04_Cierre_simulacion_sin_robot.md): evidencia de fase cerrada offline/simulacion y frontera del robot real.

## Referencias complementarias

- [03 Red y robot real](03_Red_y_robot_real.md): notas DDS generales previas al flujo especifico de Go2 por Ethernet.
