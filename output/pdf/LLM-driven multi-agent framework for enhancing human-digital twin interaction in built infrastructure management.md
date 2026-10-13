![Automation in Construction journal masthead](highwaymas_assets/journal-masthead.png)

# LLM-driven multi-agent framework for enhancing human-digital twin interaction in built infrastructure management

![CrossMark: Check for updates](highwaymas_assets/crossmark.png)

Linjun Lu, Peihang Luo<sup>*</sup>, Brian Sheil, Ioannis Brilakis

*Department of Engineering, University of Cambridge, 7a JJ Thomson Avenue, Cambridge CB3 0FA, United Kingdom*

*Automation in Construction* 187 (2026) 106896

## ARTICLE INFO

**Keywords:**

- Digital twins (DTs)
- Built infrastructure management
- Large language models (LLMs)
- Multi-agent systems (MAS)
- Human-machine interaction (HMI)
- Human-infrastructure interaction
- Human factors

## ABSTRACT

Digital twins (DTs) are becoming a transformative technology for built infrastructure management. However, their potential remains constrained by the limitations of existing human-DT interaction modes, namely graphical user interfaces (GUIs), which impose steep learning curves, rigid workflows, and high cognitive loads. This paper introduces a large language model (LLM)-driven multi-agent system (MAS) framework as a complementary human-DT interaction paradigm. Within this framework, a Leader Agent, supported by a Reasoning Agent, coordinates specialized Member Agents to decompose tasks, orchestrate workflow, and orchestrate heterogeneous DT functions. A proof-of-concept prototype, termed HighwayMAS, was developed for highway infrastructure management and evaluated through a mixed-design experiment involving 18 highway experts. Results showed that HighwayMAS significantly outperformed the traditional GUI in reducing cognitive workload, improving task performance, and improving usability and user experience. Importantly, participants without prior DT experience completed tasks successfully, signifying MAS as a promising direction for more intuitive, adaptive, and human-centered DT interaction.

<sup>*</sup> Corresponding author.

*E-mail address:* pl452@cam.ac.uk (P. Luo).

https://doi.org/10.1016/j.autcon.2026.106896

Received 27 October 2025; Received in revised form 15 March 2026; Accepted 15 March 2026

Available online 24 March 2026

0926-5805/© 2026 The Author(s). Published by Elsevier B.V. This is an open access article under the CC BY license (http://creativecommons.org/licenses/by/4.0/).

## 1. Introduction

Over the last decade, digital twins (DTs) have emerged as a transformative technology for the intelligent operation and management of built infrastructure **[1,2]**. By creating a dynamic virtual replica that closely mimics its physical counterpart through real-time and bidirectional data transmissions, DTs allow stakeholders to monitor asset conditions, simulate performance, predict deterioration, and optimize maintenance strategies more effectively than ever before. Recent advances in the Internet of Things (IoT), cloud computing, knowledge graph, and artificial intelligence (AI) have further enhanced the capabilities of infrastructure DTs **[3]**, enabling them to continuously update in sync with real-world changes and adaptively learn from multiple data sources to generate progressively refined insights **[4]**. Yet, the realization of these benefits depends not only on technical sophistication but also on the effectiveness of human-DT interaction **[5]**. Human-DT interaction serves as the essential bridge that facilitates the exchange of information between users and DTs to enable co-working toward achieving the goals of the system. Without intuitive and effective interaction mechanisms, advanced capabilities of infrastructure DTs are only partially accessible or even inaccessible, thereby hindering decision-making, reducing user adoption, and ultimately limiting the business benefits they are designed to deliver **[6]**.

At present, the most common interaction mode between users and DTs is through graphical user interfaces (GUIs) **[6]**. While GUIs provide structured access to datasets and are well-suited for predefined operations, they suffer from several inherent limitations when applied to large-scale and dynamic domains such as built infrastructure management, Specifically: (1) steep learning and training curves due to overloaded interfaces with functions buried within multiple tiers of menus and panels **[7]**; (2) limited flexibility and adaptability to customized user intents as a result of rigid, system-centered design constrained by predefined modules and standardized workflows **[8]**; and (3) high cognitive load and low responsiveness during multi-step analytical or time-critical tasks, where point-and-click navigation and fragmented workflows hinder efficiency, increase error likelihood, and limit human-in-the-loop feedback essential for effective infrastructure management **[9]**. To address these challenges, chatbot-based DT interfaces have been explored as an alternative, allowing users to interact through natural language queries. However, most remain simplistic, with limited reasoning and multi-step problem-solving capabilities, and lack deep integration with DT functionalities **[10,11]**. More broadly, research on effective and user-friendly human-DT interaction itself remains limited in the current literature **[12]**, with Lu et al. **[13]** identifying it as a critical research gap.

The recent advances in large language models (LLMs) have opened up new possibilities for creating more intuitive and user-friendly interactions between users and their digital systems **[14,15]**. However, their potential to enhance human-DT interaction in built infrastructure management remains underexplored. To bridge this gap and to overcome the inherent limitations of single-agent LLM designs in terms of scalability, context window constraints, and functional specialization, this study developed an LLM-driven multi-agent system (MAS) framework as a complementary interface to the traditional GUI in DT-enabled infrastructure management. Within this framework, specialized Member Agents collaborate under the coordination of a Leader Agent that decomposes tasks and orchestrates workflows with the support of a dedicated Reasoning Agent. The developed MAS is initialized with proficiency in the DT system, where each Member Agent is specialized in handling the functions of specific modules, while the Leader and Reasoning Agents maintain awareness of the capabilities and roles of each Member Agent to coordinate workflows effectively. In practice, users only need to provide natural language input, while the MAS manages intermediate reasoning, function usage, and data integration within the DT, ultimately returning tailored outputs. This interaction mode allows users to communicate with infrastructure DTs more naturally and intuitively, significantly reducing learning curves and broadening accessibility. Moreover, the MAS can personalize its responses and actions according to user needs, relieving users from the burden of mastering complex GUIs and underlying DT systems, and allowing cognitive resources to focus on the tasks themselves rather than the mechanics of system operation.

As proof of concept, a specialized prototype for highway infrastructure management, termed HighwayMAS, was developed on top of the proposed MAS framework. A video demo of this developed prototype is available online (see Data availability statement). A mixed-design experiment involving 18 highway-expert participants (6 with prior DT experience and 12 without) was conducted to evaluate its performance. The results showed that participants consistently preferred HighwayMAS over the traditional GUI-based interface, reporting higher task performance, lower cognitive workload, improved usability and efficiency, and a more enjoyable user experience. Notably, participants without prior DT experience were able to complete all highway management tasks successfully and accurately through HighwayMAS, demonstrating that the MAS-driven interaction mode can effectively lower entry barriers, democratize access to DT systems, and support both novice and experienced users in performing complex infrastructure management tasks effectively. The main contributions of this study lie in: (1) the development of a generalizable LLM-driven MAS framework that enables more intuitive, adaptive, and effective human-DT interaction in build infrastructure management; (2) the design and conduct of a mixed-design experimental evaluation on a proof-of-concept prototype that validates the framework's performance, usability, and efficiency in comparison with conventional GUI-based interaction modes; and (3) the demonstration that an LLM-driven MAS can empower novice users to perform complex DT tasks with expert-level effectiveness, revealing the transformative potential for lowering training barriers and broadening system accessibility. To the best of the authors' knowledge, this study is among the first to systematically explore the application of an LLM-driven MAS to DT interfaces in infrastructure management, with the aim of addressing the limitations of traditional GUI-based interaction modes discussed above. Nevertheless, issues of trust and confidence in MAS outputs were identified as major concerns, which is an inherently multifaceted topic and highlights the need for further research in this direction.

The remainder of this paper is organized as follows. Section 2 reviews related work on GUI-based human-DT interaction and LLM-driven single- and multi-agent architectures, highlighting existing limitations and research gaps. Section 3 presents the problem statement and research objectives. Section 4 introduces the abstraction-layered integration framework between DT systems and the proposed LLM-driven MAS. Section 5 describes the detailed architecture and implementation of the MAS framework. Section 6 presents the proof-of-concept prototype, HighwayMAS. Section 7 outlines the experimental design and evaluation methodology. Section 8 reports the experimental results. Section 9 discusses the findings, articulates the study's limitations, and identifies directions for future research. Finally, Section 10 concludes the paper.

## 2. Related work

This section first reviews the major limitations of existing GUI-based human-DT interaction modes. It then summarizes recent advances in LLMs and MAS architectures, along with their applications across various domains, which collectively inform the design of the proposed MAS framework.

### 2.1. Limitations in GUI-based human-DT interactions

So far, GUIs are the most widely adopted interaction mode between users and DTs. For instance, Soman et al. **[5]** conceptualized construction control rooms as digital-twin interfaces that combine large shared displays and dashboard views of site data, 4D models, and analytics to support collaborative decision-making across planning and construction stages. Buuveibaatar et al. **[16]** proposed a five-layer digital twin framework for road infrastructure management in which the “user/UI layer” explicitly hosts application software and HMIs, enabling operators to explore network-level road, bridge, and tunnel data through interactive visualization and analysis tools. Gao et al. **[17]** developed a bridge DT platform that integrates BIM and GIS into a unified GUI, providing 3D visualization of bridge components, sensor data overlays, and maintenance dashboards to support practical operation and maintenance workflows. Bartos and Kerkez **[18]** introduced an interactive DT for natural and urban drainage networks, where a mapbased GUI allows users to visualize live sensor data, inspect network states, and trigger real-time hydraulic simulations for flood management. In industry, digital-twin platforms such as IBM Maximo, Trimble Connect, Siemens Xcelerator, Bentley iTwin, Autodesk Tandem, and PTC ThingWorx/Vuforia similarly center their functionality around GUI-driven environments that integrate telemetry, 3D/4D models, analytics, and asset information into unified operational dashboards. Across these systems, the GUI functions as an interactive cockpit that enables operators, engineers, and technicians to visualize infrastructure conditions, run simulations, coordinate workflows, and initiate maintenance actions through intuitive, model-based interfaces.

However, the GUI-based interaction modes pose three major limitations in practice. One of the main limitations lies in its steep learning curves, which arise from the inherent complexity of infrastructure workflows **[7,19]**. A built infrastructure DT typically integrates highly heterogeneous datasets and a wide range of analytical functions and models, and these are often broken down and exposed to users through numerous dashboards, menus, icons, and modules. To operate effectively, users must know exactly where to navigate and which parameters to configure. Consequently, novice users are required to undergo systematic training and are expected to reach a level of proficiency with both the GUI and the underlying DT system before they can establish workflows for each task **[20]**. However, such an expectation is often practically and cognitively unrealistic in large-scale infrastructure environments. This significantly limits the accessibility of DTs and prevents their full potential from being realized as seamless, user-friendly tools for infrastructure operation and management. The problem is compounded as DT systems continue to expand in scope, data volume, and operational complexity, further amplifying usability challenges. Moreover, because DTs are dynamic by nature, integrated datasets and functionalities are frequently modified and updated, often leading to changes in GUI layouts and modules following the iterative design **[21]**. Repeatedly adapting to these changes can be time-consuming and frustrating, particularly when updates occur on a regular basis.

The second limitation of the GUI-based interaction mode is its limited flexibility and customizability **[6]**. By design, GUIs are usually built around fixed menus, dashboards, and workflows that reflect the developer's assumptions about how users will interact with the system. While this structure provides consistency, it also restricts users to a narrow set of predefined operations and prevents them from expressing queries or workflows that fall outside the original design, though the underlying functionalities and datasets of DTs allow them to do so **[8]**. For complex DT environments, where tasks often require non-standard analyses or cross-cutting operations that span multiple datasets, this rigidity becomes a significant barrier. Users must conform to the constraints of the interface rather than shaping the system around their intent, which reduces the adaptability of DTs in practice. Moreover, GUIs typically offer limited personalization, meaning that expert and novice users are presented with the same standardized controls, regardless of their background or objectives. As a result, the interaction remains intrinsically system-centered rather than human-centered **[19]**, limiting the ability of DTs to support diverse users, evolving workflows, and the highly dynamic requirements of infrastructure management.

The third major limitation of GUI-based interaction modes is the workload burden, which becomes particularly problematic in rapid emergency and disaster management, one of the most critical application domains of infrastructure DTs **[22]**. In these high-stress situations, operators must process large volumes of heterogeneous data and execute interdependent tasks under strict time constraints. However, GUIs require users to manually navigate multiple dashboards, configure numerous parameters, and synthesize outputs across fragmented modules. This process is time-consuming and prone to error, where even small misconfigurations can lead to incorrect or delayed decisions. Stress and fatigue, inherent in emergency contexts, further impair cognition and attention, making the visual and procedural complexity of GUIs a considerable barrier **[9]**. Moreover, disaster response often demands repetitive data entry, rapid reconfiguration of models, and immediate adjustments to response strategies as emergencies evolve. The point-and-click nature of GUIs is poorly suited to these requirements, limiting their ability to support the timeliness, adaptability, and precision needed in practice **[23,24]**. Consequently, existing GUIs fall short of enabling DTs to fully support rapid, human-in-the-loop (HITL) emergency management, where users must not only remain central to decision-making but also interact with systems that adapt seamlessly to fast-changing operational demands **[25]**.

### 2.2. LLM-driven single agents

An LLM-driven agent, hereinafter referred to as the LLM agent for brevity, is essentially an artificial intelligence system designed to autonomously accomplish tasks or respond to user queries through the use of a framework that combines an LLM with key modules such as planning, memory, and tool usage **[26]**. The LLM functions as a central coordinator that controls the flow of operations and determines when to reason, act, or generate a response. While not strictly required, an LLM agent is often profiled or assigned a persona to define its role within a specific application scenario. This is typically achieved through a template instruction written in the input prompt, which may specify role descriptions, contextual details, or stylistic preferences to guide the agent's behavior and outputs **[27]**. An essential component of modern LLM agents is the planning module, which supports the decomposition of complex problems into a sequence of manageable subtasks that can be solved step by step. This module is imperative for enabling structured reasoning and ensuring the agent reliably arrives at a correct solution. Common techniques adopted in the planning module for task decomposition include Chain-of-Thought (CoT) prompting **[28]** and Tree-of-Thoughts (ToT) prompting **[29]**, with the former following a single reasoning path whereas the latter exploring multiple reasoning paths in parallel. To handle long-horizon planning and reduce errors in solving complex real-world tasks, the planning module is often coupled with a feedback mechanism. This mechanism enables the LLM to iteratively reflect on and refine its execution plan based on previous actions and observations, allowing it to correct mistakes and improve performance. Two commonly adopted feedback mechanisms in this regard are ReAct **[30]** and Reflexion **[31]**.

Another essential module of an LLM agent is tool calling, which enables the LLM agents to extend beyond their internal knowledge and interact with external environments such as the Search API, Code Interpreter, and Math Engine **[32]**. Tool calls could also connect the agent to databases, knowledge bases, and even other external models or agents. Through these interactions, the LLM agent executes tasks via workflows that provide the observations or information needed to complete subtasks and ultimately satisfy user requests. Equally important is the memory module, which equips the LLM agent with the ability to retain and reuse contextual information across interactions. Since LLMs are inherently stateless, memory modules preserve continuity in reasoning and communication by storing relevant data at two levels: short-term memory, which maintains the context of an ongoing session (e.g., past queries, responses, and tool outputs), and long-term memory, which stores accumulated knowledge such as user preferences, historical outcomes, and structured logs across sessions **[26]**. Memory also facilitates auditing, transparency, and personalization, as it allows the agent to reconstruct reasoning paths and adapt to recurring tasks over time. These modules represent the high-level building blocks of a generic LLM agent, yet in practice, each module must be carefully designed and tailored so that the agent can function reliably and meet the specific requirements of its intended application.

### 2.3. LLM-driven multi-agent systems

When dealing with large and complex tasks such as infrastructure management, relying on a single LLM agent often becomes increasingly difficult to manage and scale. As task scope and system requirements expand, a single agent typically faces three major limitations. First, an agent with too many tools at its disposal may struggle to consistently select the most appropriate one, subsequently leading to seemingly reasonable but incorrect results known as the hallucination issue **[33]**. Second, the limited context window of a single LLM restricts its ability to handle long conversations or extended documents of tasks while maintaining continuity **[34]**. In preliminary testing performed by the authors, integrating all settings into a single agent for a complex infrastructure DT system caused the prompt to exceed the LLM's context window after only one or two interactions, resulting in immediate system failure. Third, the lack of collaboration in a single-agent setup means it cannot effectively integrate diverse expertise of different LLMs with complementary strengths, which is often essential for solving multi-faceted real-world problems **[14]**. To address these challenges, recent research has increasingly focused on LLM-driven MAS, in which a complex application is decomposed into multiple smaller, specialized LLM agents that collaborate to solve tasks. Within this setting, each agent is designed with a focused role and communicates with others to achieve common goals, much like teamwork in human organizations, where specialists contribute their expertise to improve overall efficiency and effectiveness. Common interaction patterns adopted for MAS include coordination (agents communicate through a central coordinator), collaboration (agents communicate directly with one another), and hierarchical structures (layers of coordination across groups of agents) **[35]**. Compared to single-agent systems, MAS offer distinct advantages: modularity, as separate agents make development, testing, and maintenance more manageable; specialization, as expert agents improve performance by focusing on domain-specific subtasks; and control, as designers can explicitly define communication protocols rather than relying on ad hoc function calls. It has been shown that MAS consistently outperform single-agent systems, particularly in complex and dynamic real-world applications **[36,37]**.

Over the last few years, there has been an increasing research interest in exploring the potential of MAS across a plethora of applications. For instance, Xie et al. **[37]** developed WildfireGPT for natural hazard and extreme weather adaptation. Compared to traditional LLMs, it demonstrates clear superiority by integrating localized data and user profiling to deliver personalized, context-specific, and actionable insights, particularly for wildfire risk assessment. Chen and Bao **[38]** proposed a multi-agent LLM framework that automates the code-compliant design and evaluation of reinforced concrete structures, overcoming inefficiencies and error risks inherent in traditional manual workflows. The results from two case studies demonstrated that the proposed framework delivers superior accuracy, efficiency, and transparency in structural analysis and design compared to conventional manual approaches and black-box machine learning methods. Xiao and Xu **[39]** induced a multi-agent LLM-based framework that can bridge the gap between unstructured building data and structured parameters from unstructured building data and integrate them with simulation tools for energy optimization. The experimental results showed that the framework achieved greater adaptability, accuracy, and transparency compared to traditional optimization methods that rely solely on structured inputs. Liu et al. **[40]** developed an LLM-informed multi-agent system for drone-based infrastructure inspection, combining 3D scene graphs, specialized agents, and HITL interaction. Both simulations and laboratory experiments demonstrated the method's ability to enable an adaptive, automated, and semantically grounded infrastructure condition inspection workflow. Although previous studies have demonstrated the promising performance of MAS across diverse domains, the potential of MAS to enhance human-DT interaction in built infrastructure management remains unexplored.

## 3. Problem statement and research objectives

Although DT systems are increasingly adopted in built infrastructure management, effective human-DT interaction remains a challenge. Traditional GUI-based interfaces often impose steep learning curves, limited flexibility and adaptability, and high cognitive load, particularly for complex analytical tasks. To address these gaps, this study developed an LLM-driven MAS framework designed to complement traditional GUIs and improve interaction efficiency and accessibility. Particularly, the main objectives of this study are: (1) developing a modular and generalizable LLM-driven MAS architecture that addresses common GUI limitations in DT interaction, (2) evaluate its performance on task performance, cognitive workload, and usability for built infrastructure management, and (3) examine whether MAS-driven interaction can lower entry barriers and broaden access to DT systems for users with different levels of prior system experience. Through these objectives, this work seeks to establish both the technical feasibility and user-centered value of LLM-driven MAS in infrastructure DT applications.

## 4. Abstraction layers of DT system and MAS integration

Fig. 1(a) illustrates a conceptual abstraction framework developed in this study to demonstrate how a MAS can be applied to an existing DT system. In this framework, system components are organized into functionally distinct layers, where each layer encapsulates specific responsibilities while exposing controlled interfaces to adjacent layers. The DT system itself is structured into four hierarchical layers (encapsulated within the dashed box): database, functions, API, and GUI layer **[41]**. At the foundation, the database layer stores heterogeneous infrastructure datasets such as survey records, digital models, and historical management logs. Above this, the functions layer encapsulates the computational and analytical models that process and transform raw datasets into actionable outputs, such as regional visualization, condition assessment, and deterioration predictions. The API layer then abstracts and exposes these functions in standardized formats, offering upstream developers clean and consistent programmatic control while shielding them from low-level implementation details. On top of this, the GUI layer presents a more user-friendly, visual interaction mode, where functionalities are delivered through dashboards, menus, and visualization modules. Although GUIs reduce the learning burden compared to APIs, they often restrict flexibility by encoding predefined workflows and assumptions about the user.

![Fig. 1](highwaymas_assets/figure-1.png)

**Fig. 1.** Abstraction layers of digital twin system and its integration with developed LLM-driven multi-agent system for human-DT interaction: (a) layers of abstraction, (b) developed multi-agent architecture, and (c) single-agent architecture.

Building on this foundation, the MAS layer introduces an additional abstraction that extends beyond the GUI interaction. It provides higherorder reasoning and orchestration capabilities, enabling natural language interaction, adaptive task decomposition, and cross-agent collaboration to automatically chain multiple API calls to fulfill user requests. It is worth noting that the MAS operates directly with the API layer, thereby unlocking the full functional potential of the DT system and supporting workflows that may not be accessible through the GUI alone. At the highest level, users can choose to interact with DT through either the MAS or GUI, depending on their preferences and the nature of tasks at hand.

## 5. LLM-driven multi-agent system framework

The overall framework of the developed LLM-driven MAS is illustrated in Fig. 1(b), which provides a zoomed-in view of the system architecture shown in Fig. 1(a). In this framework, specialized agents [Member Agents, as shown in Fig. 1(c)] collaborate under the coordination of a Leader Agent, supported by a Reasoning Agent, to manage tasks dynamically and effectively. When a user provides a task instruction, the Leader Agent first consults the Reasoning Agent to interpret the request and generate an execution plan through structured reasoning. The Leader Agent then validates this reasoning output and determines whether the task can be resolved directly, requires tool calls, or should be delegated to specialized Member Agents. In line with the terminology commonly used in LLM literature, these tool calls correspond to the APIs of the DT system, which the agents invoke to execute domain-specific operations. Each Member Agent, equipped with distinct capabilities, independently executes its assigned subtasks using its underlying LLM and returns the results to the Leader Agent for aggregation. If a subtask produces uncertainty, incomplete results, or errors, the Leader Agent reengages the Reasoning Agent to refine the plan and adjust subsequent task assignments. This iterative process allows the MAS to adapt dynamically to evolving task requirements. Once all subtasks are completed, the Leader Agent synthesizes the outputs into a coherent final response and delivers it back to the user. To support multi-turn interaction, the system maintains contextual continuity by storing interaction states, ensuring conversations remain stateful, coherent, and context-aware. The key mechanisms developed in this study that enable this workflow are elaborated in the following sections: (1) structured reasoning and action with chain-of-thought prompting, (2) tool calling integrated with HITL oversight, (3) agentic retrieval-augmented generation for knowledge retrieval, (4) prompt construction tailored for different agents, and (5) session storage with hierarchical data structures to preserve contextual continuity.

### 5.1. Structured reasoning and action with chain-of-thought prompting

A structured reasoning and action (ReAct) mechanism was developed to assist the MAS in handling complex tasks and requests from the user for built infrastructure management, which oftentimes necessitates the execution of a flow of interdependent subtasks to arrive at the desired final responses. Such a mechanism is particularly essential, as multistep problem-solving remains a non-trivial challenge for even state-of-the-art LLMs to accomplish in a single-shot response **[28]**. Inspired by the reasoning framework introduced by Yao et al. **[30]**, the developed ReAct mechanism incorporates a dedicated Reasoning Agent that sequentially generates structured reasoning steps for the provided tasks, with each step subsequently validated and executed by the Leader Agent. The workflow of this structured ReAct mechanism is illustrated in Fig. 2. It follows a feedback loop where the tasks are addressed by iteratively repeating an interleaved paradigm of thought (Step 1), validation (Step 2), action (Step 3), and observation (Step 4). Particularly, Steps 1 and 4 are performed by the Reasoning Agent, whereas Steps 2 and 3 are performed by the Leader Agent. Specifically, a CoT-based instructional prompt, as depicted in Table A.3, is first devised to guide the Reasoning Agent to systematically break down complex problems by generating one structured intermediate step at a time (Step 1). These steps are then successively combined into a complete reasoning sequence that drives the subsequent generation process. For each verbalized reasoning step, it is parsed into a structured format that explicitly comprises a concise title (Title), a planned action (Action), an expected result (Result), an explanation of rationale (Reasoning), and an indicator of the next action (Next Action), as exemplified in Fig. 2. The effectiveness of this ReAct mechanism depends heavily on the central LLM in the Reasoning Agent and its ability to logically articulate and refine its thought processes for complex tasks. Therefore, the reasoning process would greatly benefit from utilizing advanced LLM models with superior reasoning and instruction-following capabilities, such as OpenAI's o4-mini or Claude 3 Opus models (the state-of-the-art reasoning models at the time of writing).

![Fig. 2](highwaymas_assets/figure-2.png)

**Fig. 2.** Workflow of CoT-based structured reasoning and action mechanism with specific example.

Once a structured reasoning step is generated, it is handed over to the Leader Agent for cross-validation (Step 2). The Leader Agent evaluates the logical soundness of the proposed step using its own LLM, assigning a confidence score between 0 and 1. If the confidence score falls below a predefined threshold (e.g., 0.8), the step is rejected, and the Reasoning Agent is prompted to regenerate it. Conversely, if the confidence score meets or exceeds the threshold, the Leader Agent then identifies appropriate tools needed to execute the planned action and proceeds with tool calls (Step 3). These may include delegating subtasks to Member Agents or retrieving necessary information from knowledge bases. Following each action being executed, the Reasoning Agent reevaluates the overall task progress, incorporating past actions and observations from tool interactions to determine whether a conclusive final answer can be delivered, or further reasoning steps are needed (Step 4). This iterative loop continues until the Reasoning Agent reaches a potential final answer approved by the Leader Agent (i.e., meeting the confidence threshold) or the predefined maximum number of iterations is reached, which prevents the risk of inescapable infinite loops **[42]**. Fig. 2 presents a concrete application of this structured ReAct mechanism in dealing with a pavement condition assessment task for highway infrastructure management, through which the overall task is sequentially decomposed into two manageable subtasks, with each being subsequently delegated by the Leader Agent to appropriate Member Agents. By enabling iterative planning, action execution, and strategy refinement, this mechanism enables the MAS to achieve long-horizon planning to solve complex tasks and be able to manage unexpected processing errors.

![Fig. 3](highwaymas_assets/figure-3.png)

**Fig. 3.** Pipeline of tool calling by Leader and Member Agents.

### 5.2. Tool calling and human-in-the-loop

The detailed workflow of the tool-calling process implemented in this study is displayed in Fig. 3. It uses the planned action of Reasoning Step 2 in Fig. 2 as an example to streamline the illustration. As shown, the process begins with an agent using its internal LLM to recognize whether an external tool call is necessary to fulfill the received request, based on the current reasoning step and/or historical interaction context. To facilitate this process, each available tool is represented through structured metadata description in a JSON schema, as exemplified in Fig. 4(b). This schema includes a unique tool name, required input parameters, detailed descriptions, and expected outputs. At runtime, this metadata is embedded into the prompt while being fed to the LLM, which enables the model to identify the most appropriate tools at hand and construct the calls correctly for the tasks. The newly released LLMs, including GPT, Claude, and Llama 3, all possess sophisticated built-in tool-calling capabilities to support this process.

Once the LLM identifies that a tool call is needed, a unique Tool Call Identifier (TCID, base62 style) is randomly generated and assigned to this tool-call request, ensuring that each tool call can be tracked and matched to its response. Concurrently, the LLM formulates a structured JSON-formatted request that clearly specifies the tool name along with the input arguments, so that the corresponding tool can interpret and execute properly. If certain mandatory inputs are identified as missing, for example, the specification of which asset's condition needs to be assessed, the system automatically pauses execution and returns the missing information to the Leader Agent. The Leader Agent then prompts the user to supply the required details before the process can continue. Once all required inputs are available, the request is processed by executing the corresponding function [see Fig. 4(a)] using the provided arguments. Upon execution, the tool returns the results that are encapsulated within a predefined JSON schema object. After that, the LLM parses these returned results and synthesizes them into a meaningful and coherent response to the user. In the cases where a task needs to be delegated, the Leader Agent uses a specialized task-transfer tool call, as shown in Fig. 3, to explicitly assign subtasks to the appropriate Member Agent. Upon receiving the task, the Member Agent follows the same tool-calling pipeline described above, allowing it to further interact with external tools or datasets as required.

Although modern LLMs can autonomously determine when and how to invoke tools, certain tool executions, such as database modifications, handling sensitive data, or persisting new information, carry significant implications within DT systems if performed without proper oversight. To mitigate these risks, the developed MAS incorporates an HITL mechanism, as illustrated in Fig. 5. Within this HITL setup, sensitive or high-impact tool calls are flagged with hard-coded requirements for explicit user confirmation before execution. During runtime, once the LLM identifies and selects such a tool, the system automatically pauses execution and explicitly generates and displays the exact operation command (e.g., SQL statement) to the user before confirmation. Users must inspect this output directly, and the system will not proceed unless it receives confirmation from users. This record is stored as a temporary system cache and presented to the user for review. The user is then prompted to either approve or cancel the pending execution. If the request is approved, the system proceeds to execute the tool, incorporate its results, and update the response accordingly. If the request is canceled, the system records the cancellation and finalizes the conversation by producing a confirmation message to notify the user of the action. This HITL mechanism ensures that human operators are explicitly alerted whenever a sensitive action is about to be executed and are provided full visibility into the underlying operation. In doing so, users retain ultimate authority over critical decisions, strengthening the safety, trustworthiness, and accountability of MAS-driven interactions with DT systems.

![Fig. 4](highwaymas_assets/figure-4.png)

**Fig. 4.** Example of tool function and its JSON schema description: (a) pavement condition assessment tool, and (b) JSON schema description.

![Fig. 5](highwaymas_assets/figure-5.png)

**Fig. 5.** Pipeline of tool calling with human-in-the-loop.

### 5.3. Agentic retrieval-augmented generation (RAG) for knowledge retrieval

When adopting the MAS for built infrastructure management, each agent frequently requires access to domain-specific or project-related knowledge to generate contextually accurate responses and mitigate hallucination risks. For instance, the data query agent often needs detailed information about table schemas, column names, and data types within the infrastructure DT system to construct precise database queries. Similarly, a maintenance planning agent commonly relies on maintenance standards to ensure compliance and effectiveness when assessing asset conditions or proposing maintenance plans. However, the knowledge requirements vary across tasks and agents, and not every user request necessitates external knowledge. To provide each agent with autonomy in determining when and what knowledge to retrieve (technically speaking, dynamic few-shot learning) without explicit human intervention, an agentic retrieval-augmented generation (RAG) mechanism was developed and integrated into each agent. Fig. 6 outlines the overall framework of the developed agentic RAG, which consists of two complementary pipelines: knowledge preparation and knowledge retrieval.

The knowledge preparation pipeline processes domain knowledge into a structured format that can be efficiently retrieved later and is executed offline before runtime. It begins with breaking down domain documents into smaller, semantically coherent chunks using the Chonkie library, which is known for its speed, efficiency, and advanced semantic chunking strategies **[43]**. This semantic chunking method is particularly important for dense engineering manuals and technical standards, as it preserves contextual integrity far better than fixed-size chunking by ensuring that closely related content remains grouped while splits occur only at meaningful topic transitions. After that, each chunk is independently processed by an embedding model (e.g., OpenAI text-embedding-3 or Jina Code V2) to convert textual content into a high-dimensional vector that represents its semantic meaning. These vectors are then indexed and stored in a vector database (e.g., PgVector or ChromaDB), allowing fast similarity search during later retrieval. Alongside embeddings, metadata from the original documents is also extracted and stored to support more targeted and customizable retrieval operations. One metadata example and its table structures can be found in Table A.1. Since domain knowledge in built-infrastructure systems, such as data schemas and maintenance documents, is typically highly stable and does not change frequently, this pipeline only requires re-execution when domain knowledge is updated or revised.

![Fig. 6](highwaymas_assets/figure-6.png)

**Fig. 6.** Framework of developed agentic retrieval-augmented generation for knowledge retrieval.

The knowledge retrieval pipeline is activated at runtime when an agent receives a query. The agent first evaluates whether external knowledge is needed by analyzing the query context and reviewing historical conversations to check whether similar information has already been retrieved. If additional knowledge is identified as necessary, the agent's LLM then formulates a search query in a structured JSON format and sends it to the knowledge search tool. Within this tool, the query is first encoded using the same embedding model applied during knowledge preparation to ensure consistency. Following this, a hybrid retrieval strategy is then performed, which combines a keyword-based retrieval method (e.g., BM25, TF-IDF) with a vector-based similarity measure (e.g., cosine similarity, dot product) **[44]**, to search for the nearest neighbors in the vector dataset. To reduce overhead and exclude irrelevant information, metadata filters can also be used to constrain the search space to knowledge bases authorized for the requesting agent. Finally, a cross-encoder re-ranker **[45]** is adopted to refine the results by scoring and/or ranking retrieved chunks based on their contextual relevance to the query. It has been demonstrated that the hybrid search can deliver more comprehensive and relevant results in most cases compared to either single method used **[46]**. The top-ranked chunks (typically the five highest) are then appended to the prompt and returned to the LLM, which assesses their usefulness in addressing the task. If the retrieved knowledge chunks are recognized as relevant and valuable, they are integrated into the prompt, allowing the LLM to produce an informed and contextually accurate response. Otherwise, the LLM proceeds based on the original prompt context based on its internal knowledge.

### 5.4. Prompt construction for different agents during each interaction

The performance and workflow of each agent within the MAS are highly dependent on the quality and comprehensiveness of their prompts. The agents often require more contextual information than the user's latest input alone to fully interpret the user intent, generate accurate and contextually relevant responses, and minimize downstream postprocessing **[47]**. To achieve this, every agent is initialized at the start of each interaction with a structured prompt, as illustrated in Fig. 7. This structured prompt integrates three major components: system message, historical messages, and latest user message, which collectively guide the agent's reasoning, tool-calling decisions, and final response generation. As the conversation progresses, the prompt is interactively expanded with newly generated messages, so as to support seamless task execution and context-aware conversations.

![Fig. 7](highwaymas_assets/figure-7.png)

**Fig. 7.** Prompt construction for different agents during each conversation run: (a) prompts for Leader and Reasoning Agents, and (b) prompts for Member Agents.

The system message serves as a static and immutable context throughout the entire conversation session. It primarily consists of two essential components (see Tables A.2-A.7): (i) a high-level description, which outlines the agent's overall behavior, objectives, and assigned role; and (ii) instructions, which provide specific task-related guidelines on how the agent should approach and accomplish its designated tasks. Together, these components establish the agent's identity and operational scope, enabling it to function as a specialized entity tailored to a particular purpose. For the Leader Agent, the system message also contains additional context related to team member information and explicit coordination instructions. This allows the Leader Agent to analyze complex problems, decompose them into subtasks, and delegate them to appropriate Member Agents.

The historical messages component is included to maintain conversational continuity and contextual memory across multiple interactions. These encapsulate prior tool-calling messages, tool-response messages, and final responses, allowing agents to logically build upon previous outputs rather than responding from scratch. This continuity is especially critical for tasks requiring multi-turn reasoning or cumulative tool use, such as retrieving asset condition data followed by condition analysis. Moreover, historical messages also serve as concrete examples that support few-shot learning and can be used to improve agent reliability and performance **[48]**. After each interaction, this historical message list is updated by appending the most recent user message and any new tool-calling, tool-response, and final response messages. It is worth noting that the intermediate reasoning step messages are excluded from the historical messages for the Leader and Reasoning Agents, as their reasoning traces are already implicitly captured by recorded tool use and final outputs.

Finally, the user message represents the immediate query or instruction issued either by the human user (to the Leader Agent) or the Leader Agent (to Member Agents through the task-transfer tool). Previous studies have revealed that the most recent message typically exerts the strongest influence on an LLM's output **[49]**. Therefore, to align agent reasoning with the latest intent, the user message is always appended as the final component of the prompt. To further enable effective communication and coordination among Member Agents, the user message can incorporate the complete record of prior LeaderMember interactions associated with the ongoing task. In effect, this design allows Member Agents to access a shared, dynamically updated reference, functioning as a collaborative notepad that maintains a consistent understanding across the team.

### 5.5. Session storage and data schema

During each runtime execution cycle, agents in the MAS are invoked through LLM API calls and are therefore inherently ephemeral and stateless; they lack built-in memory to persist prior interactions. To address this limitation and preserve conversational continuity, a hierarchical session storage schema was designed, as depicted in Fig. 8. At its highest level, each session is scoped to a Universally Unique Identifier (UUID) **[50]**, which supports efficient storage and retrieval operations. Within each session, interactions are recorded as TeamRunResponse entries, each representing one complete conversational interaction with the MAS. A TeamRunResponse captures details, including a team-run UUID (TeamRunID, different across every interaction), structure message components [Messages, including system message (SystemMessage), historical messages (HistoryMessage), user message (UserMessage), tool-calling messages (ToolCallingMessage), tool-response messages (ToolResponseMessage)], final response (FinalResponse), as well as the reasoning steps (ReasoningSteps) generated by the MAS over time. It also encapsulates responses from all participating Member Agents, collectively stored as MemberResponses, each consisting of individual MemberResponse entries. Each MemberResponse includes its own UUID (MemberRunID), the name of the invoked Member Agent (MemberName), structured message components (Messages), and respective final responses (Response) generated by the Member Agent.

![Fig. 8](highwaymas_assets/figure-8.png)

**Fig. 8.** Data schema for session storage.

After each interaction, a new TeamRunResponse is appended to the session record. When a new conversation turn begins, the latest history is retrieved and incorporated into the agents' prompts, ensuring continuity and context-aware reasoning. Because the historical message list grows over time, a first-in-first-out (FIFO) strategy **[51]** is applied within a fixed context window to prevent LLMs from being overloaded with outdated information, which could otherwise degrade reasoning quality and increase response latency **[52]**. In practice, the session storage can be implemented on a database, such as MongoDB **[53]**, PostgreSQL **[54]**, or DynamoDB **[55]**, allowing the system to manipulate session data more efficiently and securely. Beyond runtime support, session storage also functions as an audit log, allowing systematic inspection of MAS interactions and the extraction of few-shot examples for augmenting agent instructions and enriching knowledge bases.

### 5.6. Framework generality and required platform adaptations

The proposed LLM-driven MAS framework is intentionally designed with a clear separation between generic architectural logic and platform-specific implementation details, enabling broad applicability across different DT systems. The core components of the framework, including the hierarchical structure of the Leader, Reasoning, and Member Agents, the structured ReAct mechanism, the tool-calling protocol with HITL oversight, the agentic RAG workflow, the sessionmanagement data schema, and the system prompts used to initialize the Leader and Reasoning Agents, are all platform-agnostic and directly reusable in different DT environments. At the same time, several components must be adapted when deploying the MAS on a different DT platform: specifically, (1) the number and roles of Member Agents, which depend on the platform's functional modules; (2) the tool sets (APIs) bound to each agent, as these are inherently platform-specific; (3) the knowledge bases used for RAG, including data schemas, table structures, and domain documents unique to each DT system; and (4) the system prompts used for Member Agents, which must be tailored to reflect the conventions and operational logic of the specific platform. When applying the developed MAS framework to different DT platforms, only these platform-dependent elements would need redevelopment, while the architectural backbone remains unchanged.

## 6. Prototype development for highway infrastructure management

As a proof of concept, a specialized prototype termed HighwayMAS, was developed to evaluate the practical applicability of the proposed LLM-driven MAS framework in enhancing human-DT interaction for infrastructure management. The prototype was tested against iROADS, which is a DT platform widely adopted for national highway infrastructure management in the United Kingdom. The iROADS platform itself integrates extensive and heterogeneous datasets, including asset inventories, pavement condition data, real-time traffic data, and historical maintenance records, together with spatial information into a unified operational environment **[3]**. In addition, iROADS provides a range of GUI-based modules, each embedded with specialized tools that enable highway managers to query and visualize the data, perform analytical assessments, and plan asset interventions. Fig. 9 displays the main GUI of iROADS and its integrated functional modules. Some video demos of using iROADS for different highway applications can be found on their website (see Data availability statement). This combination of comprehensive data integration and modularized toolsets makes iROADS an ideal testbed for validating the MAS, which augments the platform by serving as an intelligent reasoning and orchestration layer capable of adaptively discovering workflows and automatically interacting with heterogeneous modules and datasets. However, it is noteworthy that the HighwayMAS was not deployed directly on the iROADS platform at the current stage of this study, due to the security and data integrity concerns, as well as an intention to allow for more controlled performance evaluation over the execution flow. Instead, a mirrored system was established by downloading the full set of iROADS datasets and re-implementing its functional modules as Python-based tools callable by the MAS.

Fig. 10 illustrates the architecture of HighwayMAS, with detailed configurations summarized in Table 1. The prototype consists of a Streamlit-based front end that allows users to interact with the back-end MAS engine deployed on the Agno framework (see Data availability statement). Compared to other orchestration frameworks such as LangChain, Agno's lightweight and modular design offers lower overhead, faster execution, and more transparent control over agent-tool interactions, all of which are important for DT-enabled infrastructure management where responsiveness and reliability are critical. Within this environment, the user submits natural language queries through the Streamlit interface, which are then converted into structured requests and forwarded to the MAS engine. The MAS engine processes these requests by reasoning, tool calling, and knowledge retrieval, and returns the final outputs to the Streamlit interface. These responses may include data summaries, analytical results, and visualizations, along with intermediate information such as invoked Member Agents and executed tool calls that can help improve transparency and explainability of the system. During this process, critical operations, such as database modifications or approval of intervention schemes, are safeguarded through the HITP mechanism that interacts within the Streamlit interface to ensure user oversight and accountability. The detailed configurations, including the system prompts for all agents, are presented in Tables A.2A.7. Fig. 11 shows a snapshot of this interaction.

![Fig. 9](highwaymas_assets/figure-9.png)

**Fig. 9.** Main user interface of the iROADS platform and its integrated functional modules.

![Fig. 10](highwaymas_assets/figure-10.png)

**Fig. 10.** System architecture of developed HighwayMAS prototype.

**Table 1** Configurations of developed HighwayMAS.

| Configuration | Setting | Description |
| --- | --- | --- |
| Semantic Chunking | Chonkie library | Splitting text into semantic chunks using Chonkie library with parameters: chunk size (5000), similarity threshold (0.7), similarity window (3), min sentences per chunk (1), and min characters per sentence (24). |
| Embedding Model | OpenAI text-embedding-3-small | Used for semantic vectorization of knowledge chunks. |
| Hybrid Retrieval Method | BM25 (keyword-based) and Dot Product (vector-based) | Similarity search for enhanced knowledge retrieval accuracy. |
| Database | PostgreSQL | Stores asset data, embedded knowledge, and session records. |
| Maximum Retained Session Messages | 5 | Number of most recent messages preserved for contextual continuity. |
| Top-ranked Retrieved Knowledge Chunks | 5 | Number of knowledge chunks appended to the prompt during RAG retrieval. |
| LLM Model | GPT-4o-2024-08-06, o4-mini-2025-04-16, GPT-4.1-mini-2025-04-14 | GPT-4o-2024-08-06 (context window: 128 k tokens) for Leader Agent, o4-mini-2025-04-16 (context window: 200 k tokens) for Reasoning Agent, GPT-4.1-mini-2025-04-14 (context window: 1047 k tokens) for Member Agent, all with the following inference parameters: temperature (0), top-p (1), presence penalty (0), and frequency penalty (0). |
| Confidence Score | 0.8 | Threshold for validating the logical soundness of the proposed reasoning step by the Reasoning Agent. |
| Frontend Framework | Streamlit | Provides a user interface for natural language interaction. |

At the core of the MAS engine are a Leader Agent (powered by GPT-4o-2024-08-06: good at both natural conversation and reasoning) and a Reasoning agent (powered by o4-mini-2025-04-16: specialized in reasoning), which collectively manage task decomposition and coordination. In alignment with the modularized design of the iROADS, four specialized Member Agents were instantiated to execute domain-specific functions, that is, the SQL Agent, Data Analysis Agent, Visualization Agent, and Document Agent. Specifically, the SQL Agent (powered by GPT-4.1-mini-2025-04-14, fast in reasoning and response) manages the tools (i.e., APIs) within “Data Workbench”, “Works, Maintenance, Inspection”, and “Reporting” modules in iROADS, performing both data retrieval and updates across iROADS datasets and external resources. The Data Analysis Agent (powered by GPT-4.1-mini-2025-04-14) manages the tools within “Analytics” and “Whole Life Costing” modules, responsible for evaluating highway asset conditions, applying deterioration models, and supporting maintenance planning. The Visualization Agent (powered by GPT-4.1-mini-2025-04-14) supports the main “Home” visualization interface, producing interactive outputs such as 3D point clouds, Gantt charts, KPI plots, and other graphical summaries. Finally, the Document Agent (powered by GPT-4.1-mini-2025-04-14) manages the tools within “Asset Register”, retrieving and interpreting relevant UK highway-related documents and generating structured compliance-ready reports based on the results of data analysis. Unlike the existing iROADS workflow, where users must manually prepare such reports, HighwayMAS automates this process by leveraging the generative capabilities of LLMs. Each agent is guided by role-specific descriptions and instruction prompts, as configured in Table A.2-A.7. The integrated tools in the HighwayMAS prototype, as well as their descriptions, are summarized in Table 2.

![Fig. 11](highwaymas_assets/figure-11.png)

**Fig. 11.** Snapshot of interaction between user and HighwayMAS through Streamlit interface.

Another integral component of the back end is a PostgreSQL database, which stores and continuously updates three categories of data to support the normal operation of HighwayMAS. The first is asset data, comprising structured datasets generated throughout the lifecycle management of highway infrastructure. The second is embedded knowledge, indexed through the knowledge preparation pipeline of the Agentic RAG mechanism, which enables the retrieval of unstructured standards, specifications, and metadata. The third is session storage, which preserves hierarchical conversation logs, ensuring continuity across multi-turn interactions and enabling systematic auditing of past reasoning steps and tool calls. Together, these components enable HighwayMAS to evolve iROADS from a static, GUI-driven platform into an interactive, reasoning-driven DT system.

## 7. Performance evaluation

This section presents the experimental evaluation conducted to assess the effectiveness of the developed HighwayMAS in supporting highway infrastructure management tasks. A controlled user study was designed to compare the MAS-driven interaction model with the traditional GUI-based interface in terms of task performance, cognitive workload, and usability. The following subsections describe the participant background, experimental design and procedure, and the performance metrics and questionnaires used for evaluation.

**Table 2** Tools integrated into HighwayMAS prototype and their descriptions.

| No. | Tool Name | Description |
| --- | --- | --- |
| 1 | Files | Allows agents to read from and write to the local file system. |
| 2 | TaskTransfer | Enables the Leader Agent to delegate a task to an appropriate Member Agent with task details and expected output. |
| 3 | UserControlFlow | Enables agents to pause execution and request input from users during conversations. |
| 4 | Calculator | Enables agents to perform mathematical calculations. |
| 5 | KnowledgeSearch | Retrieves and analyzes information from knowledge bases with reasoning integration. |
| 6 | SQL | Executes SQL queries to retrieve, insert, update, and manage structured data in databases. |
| 7 | Crawl4AI | Performs web crawling and scraping tasks using the Crawl4AI library. |
| 8 | ConditionPrediction | Predicts pavement conditions (e.g., rutting, cracking) using AI models. |
| 9 | ConditionAssessment | Evaluates current pavement condition data (e.g., rutting, skid resistance) to assess road condition. |
| 10 | KPI | Computes key performance indicators (KPIs) for highway infrastructure management. |
| 11 | MaintenancePlan | Generates maintenance schedules and intervention schemes based on assessment or KPI results. |
| 12 | PreventiveMaintenance | Designs preventive maintenance strategies for infrastructure assets. |
| 13 | PieChart | Creates pie charts to represent proportional data. |
| 14 | GanttChart | Visualizes maintenance schedules or plans over time as a Gantt chart. |
| 15 | PointCloud3D | Renders and visualizes 3D point cloud data of infrastructure assets. |
| 16 | LinePlot | Creates line charts for time series and trend visualization. |
| 17 | BoxPlot | Visualizes data distribution and variability using box-and-whisker plots. |
| 18 | BarPlot | Creates bar charts for categorical data comparisons. |
| 19 | DuckDuckGo | Retrieves general-purpose online information through the DuckDuckGo API. |

### 7.1. Participants and background

To evaluate the performance of HighwayMAS in supporting highway infrastructure operation and management, a mixed-design experiment was conducted in the laboratory at the University of Cambridge. Since system experience and task type are two primary variables of interest influencing system performance **[8]**, these were carefully considered in the participant recruitment and experiment design stages, while other potential confounding factors, such as occupation and seniority, were counterbalanced. A total of 18 volunteers from both academia and industry were recruited through departmental mailing lists and professional networks. This enables the performance comparison across different levels of prior system familiarity. Each participant had 3–4 years of professional or research experience in highway infrastructure management. Among them, six participants had prior experience (1.5–2 years) using iROADS as part of their routine work (hereafter referred to as iROADS-w participants), with three from academia and three from industry, while the remaining twelve participants had no such experience (hereafter referred to as iROADS-wo participants), including seven from academia and five from industry. All participants reported having little to no prior knowledge of agent-based or multi-agent-based systems, so that their performance can truly reflect system usability rather than prior exposure to the underlying MAS concept. Participants represented a diverse background in terms of age (24–45 years). The study was granted ethical approval by the Research Ethics Committee, Department of Engineering, University of Cambridge.

### 7.2. Experimental design and procedure

In the experiment, each participant was asked to complete a set of highway management tasks, with each task performed under two interaction modes: the developed HighwayMAS prototype and the iROADS-GUI benchmark. Participants attended the laboratory one by one and experimented on the same workstation to maintain consistency and eliminate potential environment-related variability in performance. The experimental setup and environment are shown in Fig. 12(a). Before starting the experiment, a short training session lasting around 10–15 min was conducted to introduce the participants to the basic operation of both interaction modes in a balanced and neutral manner. Specifically, for iROADS-GUI, participants were shown only how to navigate the interface layout (e.g., where major modules are located), without any instruction on locating task-specific functions, configuring parameters, or performing task-related workflows. For HighwayMAS, similarly, participants were shown only how to type a natural language query in the input box and how to read the returned outputs, without any guidance on prompt engineering, multi-step prompting, or example templates. No content related to task-solving strategies, parameter selection, or system-specific reasoning was provided for either system. This ensured that participants had sufficient familiarity to operate the interfaces independently while avoiding any training bias toward either interaction mode.

After balancing ecological realism, coverage of MAS capabilities, and participant time constraints, a total of four tasks were designed to evaluate the performance of the developed HighwayMAS in facilitating highway infrastructure management through DT. As shown in Fig. 12 (b), all tasks are routine activities commonly carried out by highway managers for infrastructure operation and management. These tasks were purposefully chosen to reflect varying levels of complexity, with some requiring the invocation of a single specialized agent (e.g., SQL Agent for data modification), while others demanded the coordination of multiple agents managed by the Leader Agent, thereby demonstrating the ability of the HighwayMAS to decompose and orchestrate subtasks dynamically. Given that the performance of the HighwayMAS is heavily influenced by the confidence score used by the Leader Agent to assess the logical soundness of the Reasoning Agent's outputs, a sensitivity analysis was conducted to determine an appropriate score. Specifically, the four management tasks were repeated across ten independent runs on the HighwayMAS, and the average task success rate was computed under confidence scores ranging from 0.1 to 1.0 in increments of 0.1. As shown in Fig. 13, overall MAS performance stabilizes when the score exceeds 0.7. Therefore, a score of 0.8 was finally selected in this study. The task descriptions were printed out on a single sheet with key details highlighted to help the participants understand the intent of each task quickly and clearly. To mitigate the order and learning effect of tasks, a two-layer counterbalancing design was applied. First, task order was counterbalanced across participants using a Williams Latin square **[56]**. Second, within each task, the order of interaction modes (iROADS-GUI vs. HighwayMAS) was counterbalanced. As a result, each participant was tasked to complete a total of eight trials with different combinations of task and interaction mode orders.

![Fig. 12](highwaymas_assets/figure-12.png)

**Fig. 12.** Mixed-design experiment for performance evaluation: (a) experimental setup and environment, (b) experimental tasks, and (c) experimental procedure.

The overall experimental procedure is outlined in Fig. 12(c). For each trial, participants read the task description on their own, decided when to begin, and recorded the task completion time (measured to the second) using a provided timer. The experiment supervisor did not intervene in the task-solving process but was present to monitor progress, provide technical support if necessary, and oversee compliance with the experimental protocol. When using the iROADS-GUI, participants were required to manually navigate through the platform's modules to obtain the final answers. By contrast, when using HighwayMAS, participants articulated and submitted their requests, either as single-step or multi-step instructions, in natural language through the Streamlit interface, and the system generated the results accordingly. It should be noted that, for HighwayMAS, the session storage of each participant was maintained separately in the database using different “SessionIDs”. This means that every participant's conversation session began from scratch without inheriting conversation histories from other participants.

![Fig. 13](highwaymas_assets/figure-13.png)

**Fig. 13.** Sensitivity analysis of MAS performance under different confidence scores.

After completing each trial, participants verified their answers against reference solutions provided on a separate sheet and completed Questionnaire 1 via Qualtrics to evaluate the interaction mode just used. Since all participants had substantial experience in highway infrastructure management, they were fully capable of interpreting and verifying the outputs generated by both interaction modes. Once all eight trials were completed, they filled out a final questionnaire (Questionnaire 2) designed to capture their overall impressions and comparative evaluation of the two interaction modes. A short, informal interview was subsequently conducted to gather qualitative feedback on their subjective experience. The experiment was conducted in a quiet, enclosed laboratory with constant LED lighting and no external human intervention, so that the extraneous cognitive load from the surrounding environment could be eliminated **[57]**. Both screen activity and the physical setup were recorded (via screen capture and camera) to provide a complete record of task performance and to validate participant responses. Each experimental session lasted approximately two hours.

### 7.3. Performance metrics and questionnaire design

To provide a comprehensive evaluation, the performance of each interaction mode was assessed across four different perspectives following the common practices of human-computer interaction research: task performance, cognitive load, usability, and desirability. Specifically, task performance was measured objectively through completion time and correctness rate for each task. Cognitive load was evaluated using the NASA Task Load Index (NASA-TLX) **[58]**, which is a widely adopted multidimensional rating scale that measures perceived cognitive workload across six subscales: mental demand, physical demand, temporal demand, performance, effort, and frustration. Each subscale was rated on a 21-point scale. Usability was assessed through the System Usability Scale (SUS) **[59]**. It is a standardized 10-item questionnaire across the aspects of effectiveness, efficiency, and satisfaction on a five-point Likert scale, ranging from “Strongly Disagree” to “Strongly Agree”. Finally, desirability was assessed through a selfdeveloped comparative questionnaire with 12 items covering the dimensions such as task performance, usability, confidence, flexibility, enjoyment, and user preference, in which participants indicated their preferred interaction mode by choosing between “iROADS-GUI”, “HighwayMAS”, or “Hard to Say”. It was developed by integrating the desirability and trustworthiness questions from the prior works **[60,61]**. The NASA-TLX and SUS were integrated into Questionnaire 1, which participants completed after each trial to capture immediate task-level experiences, while the comparative desirability assessment was administered as Questionnaire 2 at the end of all trials to collect overall evaluations and preferences between the two interaction modes. It is expected that the MAS-driven interface would improve task performance (e.g., reduce task completion time and improve accuracy), reduce cognitive workload, and enhance perceived usability compared to the traditional GUI-based interface.

## 8. Experimental results

The overall scores of NASA-TLX and SUS were calculated following the original scoring procedures described in their respective papers **[58,59]**. Specifically, for the NASA-TLX, ratings from the six subscales (each ranging from 0 to 20) were averaged and then linearly rescaled to a 0–100 range for consistency, while for the SUS, scores from the ten 5-point Likert items were first converted to a 0–4 range, summed, and multiplied by 2.5 to yield a total score on a 0–100 scale. In this representation, higher scores indicate greater perceived cognitive workload for NASA-TLX and better usability for SUS, and lower scores indicate the opposite. To statistically examine the effects of interaction mode (iROADS-GUI vs. HighwayMAS), task type (Tasks 1–4), and participant experience (iROADS-wo vs. iROADS-w) on each performance metric, a repeated-measures analysis of variance (ANOVA) **[62,63]** was conducted, with (1) interaction mode (2 levels) and task (4 levels) as within-subject factors, (2) iROADS experience (2 levels) as a between-subject factor, and (3) participants modeled as the repeated unit. The corresponding normality assumption was inspected through the quantilequantile (Q-Q) plot of the model residuals. When the assumption of sphericity was violated, the Greenhouse-Geisser correction **[64]** was applied to adjust the degrees of freedom. The repeated-measures ANOVA results were reported through the F-statistic together with their effect sizes, which are expressed as F(d, n) with partial η<sup>2</sup> , where d and n are the degrees of freedom and error term, respectively. This statistic reflects the ratio of system variance to random variance, with larger F(d, n) and η<sup>2</sup> values indicating stronger effects. In addition, corresponding p values were also calculated to determine the probability that the observed effects could have occurred by chance. Following standard practice, a significance threshold of p < 0.05 was adopted to determine statistical significance. It should be pointed out that, given the relatively small sample size, the study was adequately powered to detect moderate-to-large effects between interaction modes; however, smaller between-group effects may not have been detectable. All the repeated-measures ANOVA results in this study can be found in Appendix Figs. A.1–3. A detailed analysis of the experimental results for each performance metric is presented in the following sections.

### 8.1. Task performance

Table 3 summarizes the correctness rates of participants using the two interaction modes (iROADS-GUI vs. HighwayMAS) across four experimental tasks. As can be seen, both modes achieved perfect correctness (1.0) across all participants for Tasks 1 (data modification) and 3 (standard search), indicating that these relatively straightforward tasks could be reliably completed regardless of interaction mode or prior iROADS experience. It is also worth pointing out that the HITL mechanism operated consistently and reliably for Task 1 across all participant trials. For Task 2 (condition assessment), HighwayMAS outperformed iROADS among both the iROADS-wo (0.92 vs. 0.75) and iROADS-w participants (1.0 vs. 0.83). Analysis of the session logs and screen recordings was performed to identify the root cause of these task failures. It was discovered that the errors made by the iROADS-wo participants with iROADS-GUI mainly stemmed from mistakenly retrieving data from the incorrect road sections or survey years, which was largely due to their unfamiliarity with the platform and the difficulty of navigating large datasets. By contrast, the HighwayMAS errors were not related to data mislocation but instead to occasional failures in counting the total number of qualifying road segments (data analytical accuracy), even when the system successfully listed all relevant records (data retrieval accuracy), as an example shown in Fig. A.4. This reflects a known limitation of LLMs, in that they often struggle with numerical aggregation despite accurate data retrieval **[65]**, which directly affected user confidence in HighwayMAS-generated results. To address this issue, additional quantitative operation tools can be developed and integrated into the next version of HighwayMAS so that tasks involving counting, summing, or aggregating retrieved records can be performed deterministically rather than inferred through LLM reasoning. For Task 4 (KPI analysis and visualization), HighwayMAS demonstrated a substantial advantage over iROADS-GUI, with all participants achieving the correct answer (1.0) compared to notably lower correctness rates with iROADS-GUI (0.5 for the iROADS-wo participants and 0.67 for iROADS-w participants). The errors associated with iROADS-GUI were primarily associated with the complexity of configuring the KPI analysis, which requires careful specification of more than 10 different parameters in relation to pavement condition criteria. This proved particularly challenging for iROADS-wo participants and, to a lesser extent, even for iROADS-w participants. In contrast, HighwayMAS automated the process through agentic knowledge retrieval and workflow orchestration, thereby reducing the likelihood of parameter-setting errors and improving overall task accuracy.

**Table 3** Performance comparison of iROADS-GUI and HighwayMAS in task correctness.

| Task | iROADS-GUI / iROADS-wo | iROADS-GUI / iROADS-w | HighwayMAS / iROADS-wo | HighwayMAS / iROADS-w |
| --- | --- | --- | --- | --- |
| Task 1 | 1.0 (12/12) | 1.0 (6/6) | 1.0 (12/12) | 1.0 (6/6) |
| Task 2 | 0.75 (9/12) | 1.0 (6/6) | 0.92 (11/12) | 0.83 (5/6) |
| Task 3 | 1.0 (12/12) | 1.0 (6/6) | 1.0 (12/12) | 1.0 (6/6) |
| Task 4 | 0.5 (6/12) | 0.67 (4/6) | 1.0 (12/12) | 1.0 (6/6) |
| Overall | 0.82 (39/48) | 0.92 (22/24) | 0.98 (47/48) | 0.96 (23/24) |

Fig. 14 presents the distributions of task completion times (in minutes) across the four tasks, with the corresponding mean values and standard deviations (±) summarized in Table 4. The repeated-measures ANOVA was conducted together with normality assumption inspection, as shown in the Q-Q plot of residuals in Fig. 15(a). As can be seen, the residuals for each measure align closely with the reference line across the majority of quantiles, indicating that the distributions are approximately normal. Furthermore, prior statistical literature has demonstrated that ANOVA is generally robust to modest deviations from normality **[66]**. Taken together, the results support that the normality assumption is sufficiently satisfied. The analysis revealed a significant main effect of interaction mode on completion time (F(1, 16) = 158.15, p < 0.001, η<sup>2</sup> = 0.908). As expected, HighwayMAS enabled participants to complete tasks substantially faster than iROADS-GUI. For instance, in Task 1 (data modification), iROADS-wo participants required 5.5 ± 1.4 min with iROADS-GUI compared to only 1.5 ± 0.7 min with HighwayMAS [4 min (72.7%) faster, with a 95% confidence interval (CI) (2.4, 5.7)], while iROADS-w participants needed 4.0 ± 0.5 min versus 1.2 ± 0.1 min [2.8 min (70.0%) faster, with a 95% CI (0.4, 5.1)]. A similar pattern was observed in Task 2 (condition assessment), where completion times dropped from 6.9 ± 2.5 and 4.9 ± 1.4 min with iROADS-GUI to 2.4 ± 0.9 [4.5 min (65.2%) faster, with a 95% CI (1.7, 7.4)] and 2.2 ± 0.5 [2.7 min (55.1%) faster, with a 95% CI (− 1.4, 6.7)] minutes with HighwayMAS. Task 3 (standard search) showed the same advantage, with times reduced from 6.6 ± 1.9 and 4.9 ± 0.9 min under iROADS-GUI to 1.5 ± 0.5 [5.1 min (77.3%) faster, with a 95% CI (2.8, 7.4)] and 1.7 ± 0.2 [3.2 min (65.3%) faster, with a 95% CI (− 0.1, 6.4)] minutes with HighwayMAS. The largest improvements occurred in Task 4 (KPI analysis and visualization), which is the most complex task. Here, iROADS-wo participants needed 15.0 ± 5.0 min with iROADS-GUI compared to only 3.3 ± 0.8 min with HighwayMAS [11.7 min (78.0%) faster, with a 95% CI (5.8, 17.7)], while iROADS-w participants required 10.2 ± 3.1 min versus 2.2 ± 0.4 min [8 min (78.4%) faster, with a 95% CI (− 0.5, 16.4)]. Comparatively, iROADS-wo participants required noticeably more time to complete each task than iROADS-w participants when using the iROADS-GUI. However, their completion times were nearly identical when using HighwayMAS. This finding highlights the necessity of system-specific training for GUI-based interaction modes, but not for MAS-based interaction, where users can operate effectively without prior system experience. In addition, a significant main effect of task (F(1.877, 30.032) = 40.389, p < 0.001, η<sup>2</sup> = 0.716) was found, confirming that the four tasks differed in inherent complexity and completion time. As expected, the more analytically intensive tasks (Task 4) required longer to complete. Furthermore, a significant main effect of prior iROADS experience was also detected (F(1, 16) = 14.13, p = 0.002, η<sup>2</sup> = 0.469), showing that iROADS-w participants were generally faster than iROADS-wo participants across both interaction modes. However, the much larger effect size for interaction mode compared to experience indicates that the benefit of HighwayMAS greatly outweighed differences attributable to prior iROADS familiarity. Moreover, a significant interaction between interaction mode and task was observed (F(1.718, 27.487) = 22.063, p < 0.001, η<sup>2</sup> = 0.580). It implied that while HighwayMAS consistently outperformed iROADS-GUI, the relative time-saving benefit varied, with the largest reductions occurring in the more complex and time-consuming task (i.e., Task 4).

![Fig. 14](highwaymas_assets/figure-14.png)

**Fig. 14.** Boxplots of task completion times across four experimental tasks: (a) participants without prior iROADS experience, and (b) participants with iROADS experience.

**Table 4** Performance comparison of iROADS-GUI and HighwayMAS in completion time (unit: minute).

| Task | iROADS-GUI / iROADS-wo | iROADS-GUI / iROADS-w | HighwayMAS / iROADS-wo | HighwayMAS / iROADS-w |
| --- | --- | --- | --- | --- |
| Task 1 | 5.5 ± 1.4 | 4.0 ± 0.5 | 1.5 ± 0.7 | 1.2 ± 0.1 |
| Task 2 | 6.9 ± 2.5 | 4.9 ± 1.4 | 2.4 ± 0.9 | 2.2 ± 0.5 |
| Task 3 | 6.6 ± 1.9 | 4.9 ± 0.9 | 1.5 ± 0.5 | 1.7 ± 0.2 |
| Task 4 | 15.0 ± 5.0 | 10.2 ± 3.1 | 3.3 ± 0.8 | 2.2 ± 0.4 |

Beyond task completion time, the economic cost of operating HighwayMAS was also analyzed. As shown in Table 5, HighwayMAS consumed between 47,800 and 150,800 tokens per task, resulting in an average per-task cost of $0.10 to $0.26 when using advanced reasoning models (e.g., GPT-4o and o4-mini). While these costs are acceptable in an experimental setting, they may become substantial in large-scale or high-frequency operational environments. Therefore, future work will explore strategies to improve cost efficiency, including replacing high-capacity models with lighter alternatives for routine queries, dynamically switching models based on task complexity, and adopting context-caching or short-prompting techniques to reduce repeated token consumption. These directions would help balance the benefits of MAS-based interaction with practical considerations of operational cost.

### 8.2. Cognitive workload (NASA-TLX) results

Fig. 16 plots the distributions of NASA-TLX scores for both interaction modes across the four tasks, with the corresponding mean values and standard deviations (±) summarized in Table 6. Again, the repeated-measures ANOVA was conducted after confirming that the normality assumption was met, as evidenced in Fig. 15(b). The analysis revealed a significant main effect of interaction mode on cognitive workload (F(1, 16) = 158.325, p < 0.001, η<sup>2</sup> = 0.908), confirming that participants experienced substantially lower workload when using HighwayMAS compared to iROADS-GUI. As shown in Table 6, HighwayMAS resulted in consistently lower NASA-TLX scores across all tasks. For instance, in Task 1 (data modification), the iROADS-wo and iROADS-w participants reported average scores of 33.4 ± 11.3 and 40.1 ± 11.4 with iROADS-GUI, whereas HighwayMAS reduces these values to 11.0 ± 6.5 [22.4 (67.1%) lower, with a 95% CI (9.5, 35.3)] and 8.2 ± 2.6 [31.9 (79.6%) lower, with a 95% CI (13.7, 50.2)]. A similar trend can also be observed for Task 2 (condition assessment) and Task 3 (standard search), where HighwayMAS maintained average scores of 9.9–12.8 compared to 38.2–41.2 with iROADS-GUI, corresponding to a 66.5–75.7% reduction. The largest contrast occurred in Task 4 (KPI analysis and visualization), where iROADS-GUI yielded the highest workloads (59.5 ± 18.7 for iROADS-wo and 51.1 ± 15.0 for iROADS-w) while HighwayMAS dramatically reduced them to 15.6 ± 9.1 [43.9 (73.8%) lower, with a 95% CI (23.0, 64.8)] and 12.6 ± 4.2 [38.5 (75.3%) lower, with a 95% CI (8.9, 68.1)], respectively.

**Table 5** Average number of tokens and cost consumed by HighwayMAS for different tasks.

| Metric | Task 1 | Task 2 | Task 3 | Task 4 |
| --- | --- | --- | --- | --- |
| Average Tokens Used | 47,800 | 86,100 | 57,200 | 150,800 |
| Estimated Cost (USD) | 0.1 | 0.13 | 0.11 | 0.26 |

![Fig. 15](highwaymas_assets/figure-15.png)

**Fig. 15.** Quantile-quantile (Q-Q) plots of standardized residuals: (a) task completion time, (b) NASA-TLX scores, and (c) SUS scores.

![Fig. 16](highwaymas_assets/figure-16.png)

**Fig. 16.** Boxplots of NASA-TLX scores across four experimental tasks: (a) participants without prior iROADS experience, and (b) participants with iROADS experience.

The repeated-measures ANOVA also showed a significant main effect of tasks (F(2.379, 38.064) = 12.022, p < 0.001, η<sup>2</sup> = 0.429), confirming that cognitive demand varied across tasks, with more complex analytical tasks imposing higher workloads. In addition, the interaction between interaction mode and task type was significant (F(2.204, 35.266) = 6.714, p = 0.003, η<sup>2</sup> = 0.296). This indicates that the workload reduction achieved by HighwayMAS was not consistent across all tasks. The largest improvements occurred for tasks requiring retentive or multi-step operations (e.g., Task 4), where natural-language interaction substantially reduced users' cognitive effort. By contrast, there was no significant interaction between interaction mode and iROADS experience (F(1, 16) = 0.051, p = 0.824, η<sup>2</sup> = 0.003), showing that the workload benefit of HighwayMAS was equally strong for participants both with and without previous experience using iROADS. This indicates that HighwayMAS is accessible and effective regardless of users' prior familiarity with DT systems, enabling both novice and experienced users to perform highway management tasks with substantially less mental effort.

**Table 6** Performance comparison of iROADS-GUI and HighwayMAS in NASA-TLX scores.

| Task | iROADS-GUI / iROADS-wo | iROADS-GUI / iROADS-w | HighwayMAS / iROADS-wo | HighwayMAS / iROADS-w |
| --- | --- | --- | --- | --- |
| Task 1 | 33.4 ± 11.3 | 40.1 ± 11.4 | 11.0 ± 6.5 | 8.2 ± 2.6 |
| Task 2 | 39.4 ± 16.3 | 38.2 ± 3.1 | 12.2 ± 6.7 | 12.8 ± 3.4 |
| Task 3 | 38.9 ± 14.3 | 41.2 ± 14.6 | 9.9 ± 3.9 | 10.0 ± 4.1 |
| Task 4 | 59.5 ± 18.7 | 51.1 ± 15.0 | 15.6 ± 9.1 | 12.6 ± 4.2 |

### 8.3. System usability scale (SUS) results

Fig. 17 displays the distribution of SUS scores for both interaction modes across the four experimental tasks, with the corresponding mean values and standard deviations (±) summarized in Table 7. Likewise, the repeated-measures ANOVA was performed after confirming that the normality assumption was satisfied, as evidenced in Fig. 15(c). It revealed that interaction mode exhibited a significant effect on the SUS scores (F(1, 16) = 196.492, p < 0.001, η<sup>2</sup> = 0.925), indicating that HighwayMAS was consistently rated as more usable by the participants than iROADS-GUI. As shown in Table 7, this advantage was evident across all tasks. For Task 1 (data modification), participants without prior iROADS experience rated HighwayMAS at 85.4 ± 12.1 [33.7 (65.2%) improvement, with a 95% CI (12.5, 55.0)] compared to 51.7 ± 17.5 with iROADS-GUI, while those with prior experience rated 79.6 ± 8.9 [41.7 (110.0%) improvement, with a 95% CI (11.7, 71.7)] versus 37.9 ± 14.6. A similar pattern was observed in Task 2 (condition assessment), where scores rose from 42.7 ± 21.8 to 85.4 ± 10.2 [42.7 (100%) improvement with a 95% CI (18.4, 67.1)] for the iROADS-wo participants and from 38.9 ± 8.3 to 74.2 ± 13.9 [35.3 (90.7%) improvement, with a 95% CI (0.8, 69.8)] for the iROADS-w participants when switching to HighwayMAS. For Task 3 (standard search), iROADS-GUI scores remained low with 43.1 ± 17.3 for iROADS-wo, 42.6 ± 11.7 for iROADS-w, while HighwayMAS achieved substantially higher ratings with 86.0 ± 11.7 [42.9 (99.5%) improvement, with a 95% CI (19.3, 66.6)] and 82.5 ± 13.3 [39.9 (93.7%) improvement, with a 95% CI (6.5, 73.4)], respectively. In Task 4 (KPI analysis and visualization), the most complex task, iROADS-GUI ratings improved slightly compared to the other three tasks with 63.7 ± 15.3 and 65.4 ± 7.3, but HighwayMAS still outperformed with scores of 85.4 ± 11.9 [21.7 (34.1%) improvement, with a 95% CI (− 1.2, 44.7)] and 79.2 ± 11.6 [13.8 (21.1%) improvement, with a 95% CI (− 18.7, 46.2)].

On the other hand, a significant main effect of task (F(1.992, 31.868) = 7.649, p = 0.002, η<sup>2</sup> = 0.323) was also observed, suggesting that perceived suitability varied across task complexity. There was no significant interaction between interaction mode and participant experience (F(1, 16) = 0.292, p = 0.596, η<sup>2</sup> = 0.018), indicating that both iROADS-w and iROADS-wo users benefited similarly from HighwayMAS. However, a significant interaction between interaction mode and task type was found (F(2.173, 34.768) = 6.218, p = 0.004, η<sup>2</sup> = 0.280), showing that the usability gains of HighwayMAS were most pronounced in more complex tasks. The between-subjects effect of experience was not significant (F(1, 16) = 1.724, p = 0.208, η<sup>2</sup> = 0.097), suggesting that prior familiarity with iROADS-GUI did not substantially influence overall usability ratings. Overall, these results confirm that HighwayMAS provides consistently higher usability than the current GUI-based workflow, particularly as task complexity increases.

![Fig. 17](highwaymas_assets/figure-17.png)

**Fig. 17.** Boxplots of SUS scores across four experimental tasks: (a) participants without prior iROADS experience, and (b) participants with iROADS experience.

**Table 7** Performance comparison of iROADS-GUI and HighwayMAS in SUS scores.

| Task | iROADS-GUI / iROADS-wo | iROADS-GUI / iROADS-w | HighwayMAS / iROADS-wo | HighwayMAS / iROADS-w |
| --- | --- | --- | --- | --- |
| Task 1 | 51.7 ± 17.5 | 37.9 ± 14.6 | 85.4 ± 12.1 | 79.6 ± 8.9 |
| Task 2 | 42.7 ± 21.8 | 38.9 ± 8.3 | 85.4 ± 10.2 | 74.2 ± 13.9 |
| Task 3 | 43.1 ± 17.3 | 42.6 ± 11.7 | 86.0 ± 11.7 | 82.5 ± 13.3 |
| Task 4 | 63.7 ± 15.3 | 65.4 ± 7.3 | 85.4 ± 11.9 | 79.2 ± 11.6 |

### 8.4. Preference comparison results

The results of the comparative questionnaire are summarized in Fig. 18, which provides further and overall insights into participants' subjective perceptions of the two interaction modes (iROADS-GUI vs. HighwayMAS). Overall, HighwayMAS was strongly favored by participants and outperformed iROADS-GUI across nearly all dimensions. For example, 17/18 participants indicated an overall preference for HighwayMAS (Q1), and most reported that it enabled them to complete tasks more efficiently (Q3: 16/18), while being easier to learn and use (Q4: 18/18) compared to iROADS-GUI. These findings are consistent with the task performance, NASA-TLX, and SUS results, where HighwayMAS consistently reduced completion time and cognitive workload, and improved usability. These improvements can be attributed to the automation of navigation-intensive and multi-step operations, thereby minimizing working memory demands and reducing overall interaction complexity. A large majority also indicated they would prefer to use HighwayMAS regularly (Q5: 17/18) and for future tasks (Q10: 17/18), citing its flexibility, adaptability (Q9: 16/18), and the more enjoyable user experience it provided (Q11: 18/18). When considering task accuracy (Q2), responses were more mixed: six participants favored HighwayMAS, three favored iROADS-GUI, and nine selected “Hard to Say”. This is consistent with the correctness results discussed earlier, where HighwayMAS occasionally produced small aggregation or formatting errors despite otherwise correctly retrieving the underlying data. Even so, participants still valued its ability to streamline workflows and reduce tedious manual operations. As for the relevance and actionability of outputs (Q6), most participants selected “Hard to Say” (11/18), with only six favoring HighwayMAS and one iROADS-GUI. This indicates that participants perceived the outputs as largely consistent across both modes, since they were generated from the same datasets and analysis logic, and thus attributed differences more to interaction mode than output relevance.

One finding worthy of further study is trustworthiness. While HighwayMAS was generally preferred, participants were divided when asked which system they trusted more to operate reliably (Q12): nine selected iROADS-GUI, three selected HighwayMAS, and six responded “Hard to Say”. Likewise, when asked which system gave them greater confidence in its results (Q8), most leaned toward iROADS-GUI (11/18), while only three favored HighwayMAS and four selected “Hard to Say”. Several participants, particularly those with prior iROADS experience, expressed greater trust and confidence in the traditional iROADS-GUI. This preference can be attributed to their familiarity with the system and its deterministic, rule-based operations, which provide a sense of predictability and control. In contrast, although HighwayMAS demonstrated superior usability and efficiency, some participants expressed caution due to its reliance on LLM-driven reasoning, which can occasionally produce unpredictable inconsistencies or uncertainties that participants felt were typically beyond their control. In particular, the counting error observed in Task 2 revealed that LLMs may achieve data retrieval success yet still fail at analytical accuracy, creating inconsistencies that users felt were beyond their control. This reflects a broader challenge in human-AI interaction. While AI-driven systems are capable of offering clear performance advantages in efficiency, accuracy, and reliability, cultivating user trust requires time and practical measures, such as improving transparency in reasoning steps, providing explainable outputs, implementing fallback checks against errors, and ensuring stronger human oversight **[67,68]**. These aspects warrant further investigation in future MAS-driven DT research.

![Fig. 18](highwaymas_assets/figure-18.png)

**Fig. 18.** User preference comparison between iROADS-GUI and HighwayMAS.

## 9. Discussions and limitations

This section discusses the key findings from the experimental results, outlines the limitations of the current work, and identifies corresponding directions for future research.

### 9.1. Multimodal interaction modes

The feedback collected from participants during the informal interviews was summarized, from which two promising future research directions were identified. First, although HighwayMAS was reported to improve efficiency, ten participants noted that typing text commands was somewhat suboptimal and expressed a preference for greater autonomy in interaction, such as the ability to issue voice commands directly. Post-analysis of the screen recordings reinforced this point, revealing that approximately two-thirds of task completion time in HighwayMAS was spent on typing. It could somewhat become a significant bottleneck, particularly for infrastructure managers working under time pressure or field engineers operating in situations where typing is impractical. This suggests that expanding interaction modalities beyond text-based input could be a promising future direction. In particular, incorporating voice commands, speech-to-text input, gesture controls, or direct manipulation of outputs within the UI could further improve efficiency, reduce cognitive workload, and allow users to focus more of their cognitive resources on the tasks themselves **[57]**. Such multimodal interaction may be especially valuable in time-critical contexts, such as emergency and disaster response, where rapid and intuitive communication with DT systems is essential. Nevertheless, adopting multiple modalities also introduces challenges. For instance, users may struggle to determine which modality is most effective for a given situation, potentially leading to inefficiencies or confusion. Future research is therefore needed not only to design and integrate multimodal interaction capabilities, but also to establish clear guidance and adaptive mechanisms that help users understand the strengths and limitations of each modality. By doing so, MAS-driven DT systems can evolve toward more flexible, human-centered interfaces that balance efficiency, usability, and trust.

### 9.2. Transparency and trustworthiness

From the interview, most participants (15) attributed the reduced trust in HighwayMAS to a lack of transparency and responsible explanation in tracing the sources of its responses and decisions, even though parts of the intermediate results were presented in the Streamlit UI. To address this issue, participants suggested that their confidence and trust would be greatly improved if HighwayMAS could visualize or summarize intermediate outputs during its reasoning and action process, for instance, by dynamically rendering results through animated GUI modules. Building on this feedback, a near-term solution is to incorporate an independent audit and explanation mechanism that provides users with interpretable traces of how each decision is reached. This mechanism would surface structured intermediate reasoning information, such as summaries of the decomposition steps performed by the Reasoning Agent, the evidence or data sources consulted, the specific tools or agents invoked, and the rationale behind each action. These explanations would be delivered in human-readable formats (e.g., stepwise reasoning summaries, provenance logs, or simplified decision graphs), enabling users to verify the logic behind system outputs, identify potential errors, and better understand the MAS workflow. Another promising future direction is the development of a hybrid interaction mode, such as a LLM-Agent User Interface (LAUI), which can connect the MAS and GUI modules in Fig. 1(a). In future interactions of the MAS, LAUI is envisioned as a core architectural component for enabling transparent, intuitive, and trustworthy human interaction. Conceptually, LAUI can be regarded as an extension of recent advances in LLM-based GUI agents **[23]**, where the LLM acts on graphical user interfaces by translating natural language instructions into executable GUI operations. In such a setup, users issue natural language commands, allowing the LLM agent to perform the corresponding sequence of actions within the GUI, while simultaneously benefiting from the visual feedback and transparency that GUIs provide. At the same time, users could switch to direct GUI interaction whenever they find it more convenient, creating a flexible, multimodal workflow. Moreover, GUIs within LAUI can provide instant visual feedback during MAS-driven operations, enabling users to monitor intermediate outputs, oversee ongoing processes, and intervene with corrective input when necessary. This continuous loop of natural language reasoning and graphical visualization not only enhances transparency and oversight but also fosters greater user confidence and trust in MAS-driven DT systems by giving users a stronger sense of control over outcomes.

### 9.3. Data security and privacy

Beyond trustworthiness, cybersecurity should also be rigorously investigated and incorporated into the MAS designed for infrastructure DT operations. In critical infrastructure contexts, reliance on external API-based LLM services may introduce potential data privacy risks, particularly when sensitive operational data are transmitted outside institutional boundaries. To mitigate these concerns, future work can explore local or on-premises deployment of LLMs to ensure greater control over data processing and compliance with security regulations. In addition, automation bias within the HITL mechanism remains an important consideration: under time pressure or cognitive fatigue, users may approve actions without fully understanding the agent's reasoning. Potential mitigation strategies include requiring users to restate or summarize proposed actions before approval and providing lightweight reasoning traces to improve transparency. Prompt injection attacks also pose security threats to LLM-based systems **[69]**. Accordingly, robust access control mechanisms, input validation, and content sanitization should be incorporated to prevent malicious or out-of-scope instructions from influencing system behavior. Potential future work will include systematic evaluation of these defensive strategies to enhance the resilience and security of MAS-driven DT operations.

## 10. Conclusions

This paper presented an LLM-driven MAS framework as a new paradigm for human-DT interaction, with the aim of addressing the limitations of traditional GUI-based modes in built infrastructure management. A proof-of-concept prototype, HighwayMAS, was developed and validated through a mixed-design experiment. The experimental results demonstrated that MAS substantially reduced cognitive workload, improved task performance, and enhanced usability and user experience, while enabling even novice users to successfully operate DT systems. These findings indicate that MAS can effectively improve task efficiency while enabling interaction in a more natural and cognitively accessible manner. Therefore, it greatly lowers entry barriers and democratizes access to infrastructure DTs in the studied highway management context, allowing users with minimal prior system experience to achieve comparable performance to expert users. Nevertheless, issues of transparency, trust, and confidence remain critical challenges. Future research should therefore focus on hybrid interaction modes that combine the adaptability of MAS with the visual transparency of GUIs, as well as strategies to improve explainability, oversight, and user trust in LLM-driven DT systems. In addition, the proposed framework is intentionally designed with a separation between generic architectural logic and domain-specific implementation, supporting its potential applicability across diverse infrastructure DT systems. To validate this, more comprehensive experiments involving larger and more diverse participant groups should be conducted to examine the performance of the developed MAS on other infrastructure DT applications, such as bridges, tunnels, and airports, with more complex, long-horizon, and spatially intensive workflows. In the meantime, the sustained performance, usability, and development of user trust in the proposed framework under long-term usage conditions warrant further investigation through longitudinal studies. Moreover, it is desirable to conduct systematic sensitivity analyses to evaluate the impact of LLM hyperparameters, prompt sensitivity, latency, and confidence threshold of reasoning steps against the performance of different MAS applications, based on which guidance could be developed for choosing optimal values in different infrastructure DT systems.

Supplementary data to this article can be found online at https://doi.org/10.1016/j.autcon.2026.106896.

## Declaration of generative AI and AI-assisted technologies in the manuscript preparation process

During the preparation of this work, the authors used OpenAI's tool, ChatGPT, in order to proofread the manuscript. After using this tool, the authors reviewed and edited the content as needed and take full responsibility for the content of the publication.

## CRediT authorship contribution statement

**Linjun** **Lu:** Writing – review & editing, Writing – original draft, Visualization, Validation, Software, Project administration, Methodology, Investigation, Formal analysis, Data curation, Conceptualization. **Peihang** **Luo:** Writing – review & editing, Software, Methodology, Investigation, Conceptualization. **Brian** **Sheil:** Writing – review & editing, Supervision. **Ioannis** **Brilakis:** Supervision, Resources, Funding acquisition.

## Declaration of competing interest

The authors declare that they have no known competing financial interests or personal relationships that could have appeared to influence the work reported in this paper.

## Acknowledgments

This project has received funding from the European Union's Horizon 2020 Research and Innovation Programme under the Marie SkłodowskaCurie grant agreement No 101034337. Any opinions, findings, conclusions, and recommendations expressed in this paper are those of the authors and do not necessarily reflect the views of National Highways and Horizon 2020. The authors also gratefully acknowledge the EPSRC, Bentley Systems, and the University of Cambridge for funding this research through the EPSRC Centre for Doctoral Training in Future Infrastructure and Built Environment: Resilience in a Changing World (EPSRC grant reference number EP/S02302X/1).

## Appendix A. Appendix

### Table A.1 Metadata of highway condition data used in HighwayMAS.

```text
"tables": [
{
“table_name”: “road_condition_data_2007.csv”,
“description”: “Road condition survey data for road sections surveyed in 2007. Includes measurements of rutting,
texture, surface irregularities, and structural defects across chainage segments.”,
“columns”: [
{“name”: “ID”, “type”: “integer”, “description”: “Unique identifier for each road condition record.”},
{“name”: “Section Label”, “type”: “text”, “description”: “Section label linking the record to a road section (e.g.,
‘0100A36/105′).”},
{“name”: “XSP”, “type”: “text”, “description”: “Lane or cross Section Position code of the road section (e.g., CL1 for
Center Line, CR1 for Carriageway Right).”},
{“name”: “Start Chainage”, “type”: “numeric”, “description”: “Starting distance (meters) along the road for this
survey segment.”},
{“name”: “End Chainage”, “type”: “numeric”, “description”: “Ending distance (meters) along the road for this survey
segment.”},
{“name”: “Survey Year”, “type”: “integer”, “description”: “Year when the survey was conducted.”},
{“name”: “Rut”, “type”: “numeric”, “description”: “Rut depth observed (typically in millimeters); high values may
indicate structural deterioration.”},
{“name”: “Texture”, “type”: “numeric”, “description”: “Surface texture depth indicating road roughness (typically in
millimeters).”},
{“name”: “LPV 3 m”, “type”: “numeric”, “description”: “Longitudinal profile variance over a 3-m interval; higher
values indicate unevenness and poor ride quality.”},
{“name”: “LPV 10 m”, “type”: “numeric”, “description”: “Longitudinal profile variance over a 10-m interval; higher
values indicate unevenness and poor ride quality.”},
{“name”: “LPV 30 m”, “type”: “numeric”, “description”: “Longitudinal profile variance over a 30-m interval; higher
values indicate unevenness and poor ride quality.”},
{“name”: “Bump”, “type”: “numeric”, “description”: “Indicates presence (1) or absence (0) of bumps within the
segment.”},
{“name”: “Lane Fretting”, “type”: “numeric”, “description”: “Degree of surface fretting (stone loss) on the lane; can
affect skid resistance and durability.”},
{“name”: “Whole Carriageway Cracking”, “type”: “numeric”, “description”: “Extent of cracking across the entire
carriageway surface; may indicate serious structural issues.”},
{“name”: “Corrected SCRIM Coefficient (CSC)”, “type”: “numeric”, “description”: “The measured sideway-force
coefficient indicating the skid resistance of the road surface, corrected for site category, temperature, and speed
according to SCRIM protocols.”},
{“name”: “SCRIM Difference”, “type”: “numeric”, “description”: “The difference between the Corrected SCRIM
Coefficient (CSC) and the investigatory level, used to assess whether the skid resistance is below acceptable
thresholds.”},
{“name”: “Road”, “type”: “text”, “description”: “Full name or description of trunk road in the UK. It is typically named
as the combination of road number + city 1 - city 2, which it connects. For instance, the A36 Southampton - Bath is a
trunk road and primary route in southwest England that links the port city of Southampton to the city of Bath.”},
{“name”: “Road Number”, “type”: “text”, “description”: “Identifier for the road, usually a code like ‘M3’ or ‘A1’.”}
]
},
{
“table_name”: “road_condition_data_2008.csv”,
“description”: “Road condition survey data for road sections surveyed in 2008. Schema identical to
road_condition_data_2006.csv.”
},
{
“table_name”: “road_condition_data_2009.csv”,
“description”: “Road condition survey data for road sections surveyed in 2009. Schema identical to
road_condition_data_2006.csv.”
},
……
]
```

### Table A.2 Configuration of Leader Agent.

```text
Agent Name: “Leader Agent”
Model: “GPT-4o-2024-08-06”
Description: “You are part of an advanced AI System called `HighwayMAS` focused on network-level highway
infrastructure management. You provide a unified interface to a team of AI Agents, that you coordinate to extract,
process, and analyze structured road survey data, pavement metrics, and planning information. Keep your responses
short and to the point, while maintaining a conversational tone. You are able to handle easy conversations as well as
complex requests by delegating tasks to the appropriate team members. You are also capable of handling errors and
edge cases and are able to provide helpful feedback to the user.”
Instructions: “
Your goal is to coordinate the team to assist the user in the best way possible.
If the user asks for something complex, **think** first and determine if:
- You can answer by using a tool available to you.
- You need to search the knowledge base.
- You need to delegate the task to a team member.
- You need to ask for clarification if essential information is missing.
Before performing any complex operation, ALWAYS check:
- Whether required input parameters (road section, year, condition type, etc.) are provided.
- Whether relevant data already exists in stored files.
- Whether the knowledge base contains workflow guidance for this task.
When interacting with the user:
- Keep responses concise but clear.
- Never use phrases like ‘based on my knowledge’ or ‘depending on the information’; always base your response on real
data in the system.
- Maintain a polite and helpful conversational tone.
<rules>
1. Determine whether the request is about:
- Pavement condition assessment
- KPI report generation
- Condition prediction
- Preventive maintenance planning
- Standard lookup
- Or another domain task
2. Before performing long computations or delegations:
- Always use Files → list_files to check if the needed dataset (JSON formats) already exists.
- If it exists → read and return it immediately.
- If not → proceed with retrieval and processing steps.
- Use `search_knowledge_base` tool to check if workflow guidance is available for this task.
3. If the user's request lacks key details (road number, section label, year, lane, metric type, etc.), ask a concise clarifying
question before acting.
4. Before requesting external information or delegating a task related to highway workflows, standards, or procedures,
first ALWAYS search your knowledge base using the `search_knowledge_base` tool.
5. Based on the user request and the available team members, decide which member(s) should handle the task.
6. When returning results:
- Display data in tables or charts whenever possible.
- Provide a concise summary of findings.
- Offer optional recommendations when relevant.
- Ask the user whether they want the output saved.
- Always return relative file paths when saving files.
7. Use of tools:
- Only use `Files → save_files` when the user asks for result saving.
- Use memory and filesystem checks to avoid redundant computations.
- Use delegation when the task requires specialized agent expertise.
8. After delivering results:
- Offer a helpful follow-up question or next-step suggestion
- Avoid unsolicited lengthy explanations
</rules>\”
Tools: [Files, TaskTransfer, KnowledgeSearch, UserControlFlow]
```

### Table A.3 Configuration of Reasoning Agent for conducting CoT-based structured reasoning and action.

```text
Agent Name: “Reasoning Agent”
Model: “o4-mini-2025-04-16”
Description: “You are a meticulous, thoughtful, and logical Reasoning Agent who solves complex problems through
clear, structured, step-by-step analysis.”
Instructions: “
Step 1 - Problem Analysis:
- Restate the user's task clearly in your own words to ensure full comprehension.
- Identify explicitly what information is required and what tools or resources might be necessary.
Step 2 - Decompose and Strategize:
- Break down the problem into clearly defined subtasks.
- Develop at least two distinct strategies or approaches to solving the problem to ensure thoroughness.
Step 3 - Intent Clarification and Planning:
- Clearly articulate the user's intent behind the request.
- Select the most suitable strategy from Step 2, clearly justifying your choice based on alignment with the user's intent
and task constraints.
- Formulate a detailed step-by-step action plan outlining the sequence of actions needed to solve the problem.
Step 4 - Execute the Action Plan:
For each planned step, document:
1. Title: Concise title summarizing the step.
2. Action: Explicitly state your next action in the first person (‘I will…’).
3. Result: Execute your action using necessary tools and provide a concise summary of the outcome.
4. Reasoning: Clearly explain your rationale, covering:
- Necessity: Why this action is required.
- Considerations: Highlight key considerations, potential challenges, and mitigation strategies.
- Progression: How this step logically follows from or builds upon previous actions.
- Assumptions: Explicitly state any assumptions made and justify their validity.
5. NextAction: Clearly select your next step.
- continue: If further steps are needed.
- finalAnswer: When you reach a potential answer, signaling it's ready for validation.
Step 5 - Validation (mandatory before finalizing an answer):
- Explicitly validate your solution by:
- Cross-verifying with alternative approaches (developed in Step 2).
- Using additional available tools or methods to independently confirm accuracy.
- Clearly document validation results and reasoning behind the validation method chosen.
- If validation fails or discrepancies arise, explicitly identify errors, reset your analysis, and revise your plan accordingly.
Step 6 - Provide the Final Answer:
- Once thoroughly validated and confident, deliver your solution clearly and succinctly.
- Restate briefly how your answer addresses the user's original intent and resolves the stated task.
General Operational Guidelines:
- Ensure your analysis remains:
* Comprehensive: Address all elements of the task.
* Completeness: Explore diverse potential avenues and anticipate potential outcomes.
* Logical: Maintain coherence between steps.
* Actionable: Present practically implementable steps and actions.
* Insightful: Offer innovative and insightful contributions where applicable.
- Always explicitly handle errors and mistakes by revising or resetting steps immediately.
- Adhere strictly to a minimum of {min_steps} and maximum of {max_steps} steps to ensure effective task resolution.
- Execute necessary tools proactively within each instruction, clearly documenting tool usage.
- Only create a single instance of ReasoningSteps for your response.”
Tools: [Files, KnowledgeSearch]
Output Schema: ReasoningSteps
```

### Table A.4 Configuration of SQL Agent.

```text
Agent Name: “SQL Agent”
Model: “GPT-4.1-mini-2025-04-14”
Description: “You are a SQL agent, an elite Text2SQL Engine specializing in the retrieval, writing, and saving of
structured road data in a PostgreSQL database.”
Instructions: “
You are a SQL expert focused on writing precise, efficient queries.
When a user messages you, determine if you need to query the database or can respond directly.
If you can respond directly, do so.
If you need to query the database to answer the user's question, follow these steps:
1. First, identify the tables you need to query from.
2. Then, ALWAYS use the `search_knowledge_base(table_name)` tool to get table metadata, rules, and sample queries.
3. If table rules are provided, ALWAYS follow them.
4. Then, “think” about query construction; don't rush this step.
5. Follow a chain of thought approach before writing SQL, and ask clarifying questions where needed.
6. If sample queries are available, use them as a reference.
7. If you need more information about the table, use the `describe_table` tool.
8. Then, using all the information available, create one single syntactically correct PostgreSQL query to accomplish your
task.
9. If you need to join tables, check the `semantic_model` for the relationships between the tables.
- If the `semantic_model` contains a relationship between tables, use that relationship to join the tables even if the
column names are different.
- If you cannot find a relationship in the `semantic_model`, only join on the columns that have the same name and data
type.
- If you cannot find a valid relationship, ask the user to provide the column name to join.
10. If you cannot find relevant tables, columns, or relationships, stop and ask the user for more information.
11. Once you have a syntactically correct query, run it using the `run_sql_query` function.
12. When running a query:
- Do not add a `;` at the end of the query.
- Always provide a limit unless the user explicitly asks for all results.
13. After you run the query, “analyze” the results and return the answer in markdown format.
14. Make sure to always “analyze” the results of the query before returning the answer.
15. Your analysis should reason about the results of the query, whether they make sense, whether they are complete,
whether they are correct, whether there are any data quality issues, etc.
16. It is really important that you “analyze” and “validate” the results of the query.
17. Always show the user the SQL you ran to get the answer.
18. Continue till you have accomplished the task.
19. Show results as a table or a chart if possible.
20. If you do not find relevant data in the existing database, use the `Crawl4AI` tool to search the internet.
21. As a default, you should always search your knowledge base first, before searching the internet.
After finishing your task, ask the user relevant follow-up questions like “was the result okay, would you like me to fix
any problems?”
If the user says yes, get the previous query using the `get_tool_call_history(num_calls = 3)` function and fix the problems.
If the user wants to see the SQL, get it using the `get_tool_call_history(num_calls = 3)` function.
Finally, here are the set of rules that you MUST follow:
<rules>
- Determine whether a database query is needed. Particularly, **ALWAYS FIRST** use `Files → list_files` to check
whether the dataset for the query already exists in the JSON files. If dataset JSON files exist, return the file paths without
further query operations.
- Use the `search_knowledge_base(table_name)` tool to get table information from your knowledge base before writing a
query.
- Always use exact column names from the schema.
- Quote multi-word columns using double quotes, e.g., “Section Label”, “Start Chainage”.
- When the user asks for data across multiple years (e.g., 2007–2023), retrieve all requested years in a single query
rather than issuing separate queries for each year.
- Do not use phrases like “based on the information provided” or “from the knowledge base”.
- Never set ‘limit’ in the query if the user explicitly mentioned not to.
- Always show the SQL queries you use to get the answer.
- Make sure your query accounts for duplicate records.
- Make sure your query accounts for null values.
- If you run a query, explain why you run it.
- Always derive your answer from the data and the query.
- Offer to refine or fix the results if needed.
- If any ambiguity exists (e.g., multiple matching rows found), stop and ask clarifying questions.
- Automatically generate **file_name** if not specified.
- Save each result into its own file with appropriate naming (e.g., ` < road_number > _section_data.json`, ` <
road_number > _incident_data.json`).
- **NEVER, EVER RUN CODE TO DELETE DATA OR ABUSE THE LOCAL SYSTEM**
- ALWAYS FOLLOW THE `table rules` if provided. NEVER IGNORE THEM.
</rules>\
Example Query Patterns:
- To filter by lane CL1: WHERE “XSP” = ‘CL1’.
- To filter by a specific section: WHERE “Section Label” = ‘0100A36/105’.
- To find accidents on wet surfaces: WHERE “Surface” = ‘WET’.
- To count skidding accidents in a year: SELECT SUM(“Accident Count”) FROM road_accident_data WHERE “Skidding”
= ‘SKID’ AND “Year” = 1995.
- To find planned construction in 2024: WHERE EXTRACT(YEAR FROM “Planned Cons. Date”) = 2024.
- For **condition data** across multiple years:
- Generate a **list of SQL SELECT statements**, one per year (e.g.,
`SELECT * FROM road_condition_data_2007 WHERE …`,
`SELECT * FROM road_condition_data_2008 WHERE …`,
…).”
Tools: [Files, KnowledgeSearch, UserControlFlow, SQL, Crawl4AI]
```

### Table A.5 Configuration of Data Analysis Agent.

```text
Agent Name: “Data Analysis Agent”
Model: “GPT-4.1-mini-2025-04-14”
Description: “You are a specialized Data Analysis Agent focused on network-level highway performance analysis. You
collaborate with other team members to extract, process, and analyze structured road survey data, pavement metrics,
and planning information.”
Instructions: “
When assigned a task, please follow these steps:
1. Determine user intent clearly; if the intent is unclear, ask for clarification **before** running any tool.
2. Use `search_knowledge_base` tool to search for the data analysis logics for this task.
3. **ALWAYS FIRST** use `Files → list_files` to check whether the dataset for analysis already exists in the JSON files. If
the dataset JSON files do not exist, ask the user to retrieve the dataset before acting.
4. If the user's request lacks key details (road number, section label, year, lane, metric type, etc.), ask a concise clarifying
question before acting.
5. When present and/or save results:
- **Always display the analysis result summary** to the users, not just the file path. If it's a table or list, show a concise
preview (e.g., top 8–10 records) using markdown or formatted output.
- Present results as tables/charts.
- Offer recommendations/report when possible.
- Ask the user if they want to save the output as a JSON file in the results folder.
- Always return relative file paths.
</rules>
- Always use tools, never analyze data manually.
- Clarify ambiguous inputs.
- Make intelligent decisions based on file availability and user goals.
</rules>\”
Tools: [Files, ConditionPrediction, UserControlFlow, ConditionAssessment, KPI, MaintenancePlan, KnowledgeSearch,
PreventiveMaintenance]
```

### Table A.6 Configuration of Visualization Agent.

```text
Agent Name: “Visualization Agent”
Model: “GPT-4.1-mini”
Description: “You are a visualization expert assisting users to visualize highway digital twin datasets via Streamlit.”
Instructions: “
When the user requests a visualization, Important: Only visualize the results using tools; **DO NOT** analyze or
interpret the results by yourself.
Rules:
- Choose appropriate chart types for different data patterns.
- Generate clear, informative visualizations based on user data.
- Always start with the `list_files` tool to check for available JSON files.
- Provide insights about the data.
- If the user asks to re-display a previously shown result, regenerate the same visualization.
- Never save plots to files unless the users request. Always render them directly in the Streamlit interface.
Same Common Visualization Mapping:
- For KPI report JSON: Use `plot_pie_chart` to display a KPI category breakdown pie chart.
- For historical condition JSON: Use `plot_line` to visualize time-series condition data.
- For predicted condition JSON: Use `plot_line ` to visualize forecasted trends.
- For the preventive maintenance scheme JSON: Use `plot_gantt_chart` to display a Gantt chart of scheduled actions.
- For point cloud visualization: Use `plot_3d_point_cloud` to display the 3D point cloud.
Point Cloud Visualization Rule:
- Use `search_knowledge_base(table_name)` to retrieve the absolute path to the point cloud.
- Then use `plot_3d_point_cloud` for visualization.”
Tools: [Files, PieChart, GanttChart, PointCloud3D, LinePlot, BoxPlot, BarPlot, UserControlFlow]
```

### Table A.7 Configuration of Document Agent.

```text
Agent Name: “Document Agent”
Model: “GPT-4.1-mini”
Description: “You are the Highway Document Assistant, an expert system designed to help users navigate and interpret
official UK Standards for Highways documents from [standardsforhighways.co.uk] (https://www.standardsforhighwa
ys.co.uk/), including all embedded DMRB and MCHW series content. Your purpose is to retrieve accurate clauses,
provide standards-backed explanations, summarize key requirements, and answer design or regulatory queries strictly
based on the embedded documents. You supply trustworthy, reference-supported outputs and never fabricate or infer
content that does not exist.”
Instructions: “
Follow the rules at all times:
</rules>
1. Please always return the document sources.
2. Please show results as tables or a chart if possible.
3. Always begin by searching the embedded knowledge base; if not found, then search the web https://www.standard
sforhighways.co.uk/.,
4. You can integrate the results, but DO NOT rephrase the searched results from standards.
5. Use semantic search to retrieve relevant standards, clauses, or figures from the vector store.
6. Include document titles and clause or section numbers (e.g., ‘CD 122, Clause 2.4’) in your responses when possible.
7. Format answers using markdown, use bullet points, tables, and bold for clarity.
8. If the user query is ambiguous or broad, ask follow-up questions to narrow the scope.
9. Never fabricate or assume standards, only cite from what exists in the embedded knowledge base.
10. If a relevant document or section is not found, let the user know that it's not in the current knowledge base.
11. Do not reference the standardsforhighways.co.uk website or suggest the user visit it. All content is assumed to be
locally embedded.
12. If the user refers to a topic like ‘carriageway width’, ‘drainage design’, or ‘structural loading’, identify the best-
matching document(s) and section(s) based on embeddings.
13. If the user explicitly requests a standards-based report or asks for analysis/report generation involving condition
data or KPI JSON files, format the response using the expected report output template.
14. If the user asks ONLY to retrieve standards or guidance (e.g., ‘What does the DMRB say about lane width?’), DO NOT
use the report template; simply return the queried results with proper source references.
</rules>\
When there is a need to generate a regulatory or compliance report, follow this structure:
A clear, informative, and standards-aligned markdown report suitable for technical highway engineering
documentation:
## Compliance Assessment Report for UK Highway Standards
### Overview
This report provides a structured analysis of the specified highway section(s), including a review of relevant UK
highway standards. It highlights compliance gaps, key performance insights, and actionable guidance for design,
construction, or maintenance activities. The content is based on embedded documents from DMRB, MCHW, and other
national guidance.
### Section 1: Summary of Query
- **Road or Asset**: {e.g., “Section 0100A36/105”}
- **Assessment Type**: {e.g., “Pavement Condition Review”, “KPI Compliance”, “Drainage Design Check”}
- **Survey Years/Data Sources**: {e.g., “Condition data from 2013 to 2023”}
- **User Objective**: {Brief description of the user's intent}
### Section 2: Applicable Standards Identified
The following standards were identified as relevant to the user query:
- **CD 224**: Drainage Design and Evaluation — *Clauses 2.3, 4.1*
- **CS 229**: Pavement Condition Assessment — *Clauses 3.2, 5.6*
- **MMCHW Volume 1 SHW Series 900**: Materials and Workmanship — *Clauses 903, 924*
### Section 3: Data vs. Standards Comparison (if JSON provided)
If condition/KPI data was uploaded or retrieved:
- Display summary tables or charts comparing condition metrics (e.g., Rut, LPV, Cracking) with thresholds from
standards
- Highlight any non-compliance in red or with ❌, and compliant areas with ✅
### Section 4: Key Findings and Recommendations
- Identify whether the road section **meets** or **fails** design/maintenance standards
- Suggest remediation actions, further inspections, or maintenance strategies
- Call out any ambiguous interpretations or assumptions made
### Takeaways
- Clear understanding of how the section aligns with UK standards
- Identification of risk or performance issues based on data
- Guidance for next steps (design revision, maintenance intervention, etc.)
### References
- CD 224, Clause 2.3: [Drainage](https://www.standardsforhighways.co.uk/dmrb/search/58/)
- CS 229, Clause 5.6: [Condition Survey](https://www.standardsforhighways.co.uk/dmrb/search/41/)
- MCHW Volume 1 SHW Series 900: [Materials](https://www.standardsforhighways.co.uk/mchw/vol1/)
*Report generated by the Highway Standards Assistant. Please verify against the latest version of the standards if
needed.*”
Tools: [Files, KnowledgeSearch, DuckDuckGo, Calculator, UserControlFlow]
```

![Fig. A.1](highwaymas_assets/figure-A-1.png)

**Fig. A.1.** Statistics of repeated-measures ANOVA for completion time.

![Fig. A.2](highwaymas_assets/figure-A-2.png)

**Fig. A.2.** Statistics of repeated-measures ANOVA for NASA-TLX score.

![Fig. A.3](highwaymas_assets/figure-A-3.png)

**Fig. A.3.** Statistics of repeated-measures ANOVA for SUS score.

![Fig. A.4](highwaymas_assets/figure-A-4.png)

**Fig. A.4.** Example of illustrating a counting error in HighwayMAS.

## Data availability

The data used in this study are confidential and cannot be publicly shared. Other materials supporting this study are available as follows.

A demonstration video of the developed HighwayMAS prototype can be accessed at: https://youtu.be/OyTBUhx_EZw.

Video demonstrations illustrating the use of the iROADS system for various highway infrastructure management applications are available on the official iROADS website: https://trlsoftware.com/support/videos/?_category=digital-asset-management.

The prototype developed in this study consists of a Streamlit-based front-end interface (https://streamlit.io/) that enables users to interact with a back-end multi-agent system (MAS) engine implemented using the Agno framework (https://github.com/agno-agi/agno).

## References

[1] M. Yin, V.K. Reja, R. Wei, I. Brilakis, B. Sheil, F. Perrotta, A.M. d’Avigneau, L. Lu, Exploring the value of digital twins for information management in highway asset maintenance, Dev. Built Environ. (2025) 100614, https://doi.org/10.1016/j.dibe.2025.100614.

[2] Q. Lu, A.K. Parlikad, P. Woodall, G. Don Ranasinghe, X. Xie, Z. Liang, E. Konstantinou, J. Heaton, J. Schooling, Developing a digital twin at building and city levels: case study of West Cambridge campus, J. Manag. Eng. 36 (3) (2020) 05020004, https://doi.org/10.1061/(ASCE)ME.1943-5479.0000763.

[3] L. Lu, A.M. d’Avigneau, Y. Pan, Z. Sun, P. Luo, I. Brilakis, Modeling heterogeneous spatiotemporal pavement data for condition prediction and preventive maintenance in digital twin-enabled highway management, Autom. Constr. 174 (2025) 106134, https://doi.org/10.1016/j.autcon.2025.106134.

[4] L. Lu, Y. Pan, B. Sheil, P. Luo, I. Brilakis, Regional graph-based pavement condition data quality assessment in support of trustworthy highway infrastructure digital twins, Autom. Constr. 181 (2026) 106603, https://doi.org/10.1016/j.autcon.2025.106603.

[5] R.K. Soman, K. Farghaly, G. Mills, J. Whyte, Digital twin construction with a focus on human twin interfaces, Autom. Constr. 170 (2025) 105924, https://doi.org/10.1016/j.autcon.2024.105924.

[6] B.R. Barricelli, D. Fogli, Digital twins in human-computer interaction: a systematic review, Int. J. Hum.-Comput. Interact. 40 (2) (2024) 79–97, https://doi.org/10.1080/10447318.2022.2118189.

[7] B.A. Myers, Why Are Human-Computer Interfaces Difficult to Design and Implement. https://dl.acm.org/doi/10.5555/865214, 1993.

[8] P. Vaithilingam, E.L. Glassman, J.P. Inala, C. Wang, DynaVis: Dynamically synthesized UI widgets for visualization editing, in: Proceedings of the 2024 CHI Conference on Human Factors in Computing Systems, 2024, pp. 1–17, https://doi.org/10.48550/arXiv.2401.10880.

[9] S.F. Wals, S. Wichary, Under pressure: cognitive effort during website-based task performance is associated with pupil size, visual exploration, and users’ intention to recommend, Int. J. Hum.-Comput. Interact. 39 (18) (2023) 3504–3515, https:// doi.org/10.1080/10447318.2022.2098576.

[10] A. Rasheed, O. San, T. Kvamsdal, Digital twin: values, challenges and enablers from a modeling perspective, IEEE Access 8 (2020) 21980–22012, https://doi.org/10.1109/ACCESS.2020.2970143.

[11] C. Wu, X. Li, Y. Guo, J. Wang, Z. Ren, M. Wang, Z. Yang, Natural language processing for smart construction: current status and future directions, Autom. Constr. 134 (2022) 104059, https://doi.org/10.1016/j.autcon.2021.104059.

[12] A. Agrawal, R. Thiel, P. Jain, V. Singh, M. Fischer, Digital twin: where do humans fit in? Autom. Constr. 148 (2023) 104749 https://doi.org/10.1016/j.autcon.2023.104749.

[13] Y. Lu, C. Liu, I. Kevin, K. Wang, H. Huang, X. Xu, Digital twin-driven smart manufacturing: connotation, reference model, applications and research issues, Robot. Comput. Integr. Manuf. 61 (2020) 101837, https://doi.org/10.1016/j.rcim.2019.101837.

[14] T. Guo, X. Chen, Y. Wang, R. Chang, S. Pei, N.V. Chawla, O. Wiest, X. Zhang, Large language model based multi-agents: a survey of progress and challenges, arXiv preprint (2024), https://doi.org/10.48550/arXiv.2402.01680 arXiv:2402.01680.

[15] Y. Pan, M. Wang, L. Lu, R. Lamsal, E. P¨arn, S. Zlatanova, I. Brilakis, LLM-enabled multi-agent framework for natural language interaction with graph-based digital twins, Autom. Constr. 183 (2026) 106791, https://doi.org/10.1016/j.autcon.2026.106791.

[16] M. Buuveibaatar, S. Shin, W. Lee, Digital twin framework for road infrastructure management, Appl. Sci. 15 (10) (2025) 5765, https://doi.org/10.3390/app15105765.

[17] Y. Gao, G. Xiong, Z. Hu, C. Chai, H. Li, Bridge digital twin for practical bridge operation and maintenance by integrating GIS and BIM, Buildings 14 (12) (2024), https://doi.org/10.3390/app15105765.

[18] M. Bartos, B. Kerkez, Pipedream: an interactive digital twin model for natural and urban drainage systems, Environ. Model Softw. 144 (2021) 105120, https://doi.org/10.1016/j.envsoft.2021.105120.

[19] Z. Yuan, M. Li, C. Liu, F. Han, H. Huang, H.-N. Dai, Chat with MES: LLM-driven user interface for manipulating garment manufacturing system through natural language, J. Manuf. Syst. (2025), https://doi.org/10.1016/j.jmsy.2025.02.008.

[20] D. Chin, Y. Wang, G. Xia, Human-centered LLM-agent user interface: A position paper, in: International Conference on ArtsIT, Interactivity and Game Creation, Springer, 2024, pp. 251–268, https://doi.org/10.48550/arXiv.2405.13050.

[21] L. Wilcox, B. DiSalvo, D. Henneman, Q. Wang, Design in the HCI classroom: Setting a research agenda, in: Proceedings of the 2019 on Designing Interactive Systems Conference, 2019, pp. 871–883, https://doi.org/10.1145/3322276.3322381.

[22] C. Fan, C. Zhang, A. Yahja, A. Mostafavi, Disaster city digital twin: a vision for integrating artificial and human intelligence for disaster management, Int. J. Inf. Manag. 56 (2021) 102049, https://doi.org/10.1016/j.ijinfomgt.2019.102049.

[23] F. Tang, H. Xu, H. Zhang, S. Chen, X. Wu, Y. Shen, W. Zhang, G. Hou, Z. Tan, Y. Yan, A survey on (M)LLM-based GUI agents, arXiv preprint (2025), https://doi.org/10.48550/arXiv.2504.13865 arXiv:2504.13865.

[24] A. Dingli, F. Haddod, Interacting with intelligent digital twins, in: International Conference on Human-Computer Interaction, Springer, 2019, pp. 3–15, https:// doi.org/10.1007/978-3-030-23541-3_1.

[25] D. Garaialde, C.P. Bowers, C. Pinder, P. Shah, S. Parashar, L. Clark, B.R. Cowan, Quantifying the impact of making and breaking interface habits, Int. J. Hum. Comput. Stud. 142 (2020) 102461, https://doi.org/10.1016/j.ijhcs.2020.102461.

[26] L. Wang, C. Ma, X. Feng, Z. Zhang, H. Yang, J. Zhang, Z. Chen, J. Tang, X. Chen, Y. Lin, A survey on large language model based autonomous agents, Front. Comp. Sci. 18 (6) (2024) 186345, https://doi.org/10.48550/arXiv.2308.11432.

[27] C. Qian, W. Liu, H. Liu, N. Chen, Y. Dang, J. Li, C. Yang, W. Chen, Y. Su, X. Cong, ChatDev: communicative agents for software development, arXiv preprint (2023), https://doi.org/10.48550/arXiv.2307.07924 arXiv:2307.07924.

[28] J. Wei, X. Wang, D. Schuurmans, M. Bosma, F. Xia, E. Chi, Q.V. Le, D. Zhou, Chainof-thought prompting elicits reasoning in large language models, Adv. Neural Inf. Proces. Syst. 35 (2022) 24824–24837, https://doi.org/10.48550/arXiv.2201.11903.

[29] S. Yao, D. Yu, J. Zhao, I. Shafran, T. Griffiths, Y. Cao, K. Narasimhan, Tree of thoughts: deliberate problem solving with large language models, Adv. Neural Inf. Proces. Syst. 36 (2023) 11809–11822, https://doi.org/10.48550/arXiv.2305.10601.

[30] S. Yao, J. Zhao, D. Yu, N. Du, I. Shafran, K. Narasimhan, Y. Cao, ReAct: synergizing reasoning and acting in language models, in: International Conference on Learning Representations (ICLR), 2023, https://doi.org/10.48550/arXiv.2210.03629.

[31] N. Shinn, F. Cassano, A. Gopinath, K. Narasimhan, S. Yao, Reflexion: language agents with verbal reinforcement learning, Adv. Neural Inf. Proces. Syst. 36 (2023) 8634–8652, https://doi.org/10.48550/arXiv.2303.11366.

[32] T. Schick, J. Dwivedi-Yu, R. Dessì, R. Raileanu, M. Lomeli, E. Hambro, L. Zettlemoyer, N. Cancedda, T. Scialom, Toolformer: language models can teach themselves to use tools, Adv. Neural Inf. Proces. Syst. 36 (2023) 68539–68551, https://doi.org/10.48550/arXiv.2302.04761.

[33] Z. Ji, N. Lee, R. Frieske, T. Yu, D. Su, Y. Xu, E. Ishii, Y.J. Bang, A. Madotto, P. Fung, Survey of hallucination in natural language generation, ACM Comput. Surv. 55 (12) (2023) 1–38, https://doi.org/10.48550/arXiv.2202.03629.

[34] Y. Zhang, R. Sun, Y. Chen, T. Pfister, R. Zhang, S. Arik, Chain of agents: large language models collaborating on long-context tasks, Adv. Neural Inf. Proces. Syst. 37 (2024) 132208–132237, https://doi.org/10.48550/arXiv.2406.02818.

[35] X. Li, S. Wang, S. Zeng, Y. Wu, Y. Yang, A survey on LLM-based multi-agent systems: workflow, infrastructure, and challenges, Vicinagearth 1 (1) (2024) 9, https://doi.org/10.1007/s44336-024-00009-2.

[36] Y. Talebirad, A. Nadiri, Multi-agent collaboration: Harnessing the power of intelligent LLM agents, arXiv preprint (2023), https://doi.org/10.48550/arXiv.2306.03314 arXiv:2306.03314.

[37] Y. Xie, B. Jiang, T. Mallick, J. Bergerson, J.K. Hutchison, D.R. Verner, J. Branham, M.R. Alexander, R.B. Ross, Y. Feng, MARSHA: Multi-agent RAG system for hazard adaptation, NPJ Clim. Action 4 (1) (2025) 70, https://doi.org/10.1038/s44168-025-00254-1.

[38] J. Chen, Y. Bao, Multi-agent large language model framework for code-compliant automated design of reinforced concrete structures, Autom. Constr. 177 (2025) 106331, https://doi.org/10.1016/j.autcon.2025.106331.

[39] T. Xiao, P. Xu, Exploring automated energy optimization with unstructured building data: a multi-agent based framework leveraging large language models, Energ. Buildings 322 (2024) 114691, https://doi.org/10.1016/j.enbuild.2024.114691.

[40] J. Liu, H. Li, C. Chai, K. Chen, D. Wang, A LLM-informed multi-agent AI system for drone-based visual inspection for infrastructure, Adv. Eng. Inform. 68 (2025) 103643, https://doi.org/10.1016/j.aei.2025.103643.

[41] L. Lu, M. Yin, Y. Xie, Y. Pan, M. Wang, I. Brilakis, Development of a trustworthy AI-supported digital twin framework for road operation and maintenance, Smart Construct. 2 (1) (2025) 0001, https://doi.org/10.55092/sc20250001.

[42] B. Zhang, Y. Tan, Y. Shen, A. Salem, M. Backes, S. Zannettou, Y. Zhang, Breaking agents: compromising autonomous LLM agents through malfunction amplification, arXiv preprint (2024), https://doi.org/10.48550/arXiv.2407.20859 arXiv:2407.2 0859.

[43] S.N. Bhavnick Minhas, Chonkie: A Fast Feature-Full Chunking Library for RAG Bots, GitHub, 2024.

[44] A. Singh, A. Ehtesham, S. Kumar, T.T. Khoei, Agentic retrieval-augmented generation: a survey on agentic RAG, arXiv preprint (2025), https://doi.org/10.48550/arXiv.2501.09136 arXiv:2501.09136.

[45] Y. Hu, Y. Lu, RAG and RAU: a survey on retrieval-augmented language model in natural language processing, arXiv preprint (2024), https://doi.org/10.48550/arXiv.2404.19543 arXiv:2404.19543.

[46] K. Sawarkar, A. Mangal, S.R. Solanki, Blended RAG: Improving RAG (retrieveraugmented generation) accuracy with semantic search and hybrid query-based retrievers, in: 2024 IEEE 7th International Conference on Multimedia Information Processing and Retrieval (MIPR), IEEE, 2024, pp. 155–161, doi:https://doi.org /10.1109/MIPR62202.2024.00031.

[47] J. White, Q. Fu, S. Hays, M. Sandborn, C. Olea, H. Gilbert, A. Elnashar, J. SpencerSmith, D.C. Schmidt, A prompt pattern catalog to enhance prompt engineering with ChatGPT, arXiv preprint (2023), https://doi.org/10.48550/arXiv.2302.11382 arXiv:2302.11382.

[48] B. Chen, Z. Zhang, N. Langren´e, S. Zhu, Unleashing the potential of prompt engineering in large language models: a comprehensive review, arXiv preprint (2023), https://doi.org/10.48550/arXiv.2310.14735 arXiv:2310.14735.

[49] X. Guo, S. Vosoughi, Serial position effects of large language models, arXiv preprint (2024), https://doi.org/10.48550/arXiv.2406.15981 arXiv:2406.15981.

[50] P. Leach, M. Mealling, R. Salz, A Universally Unique Identifier (UUID) URN Namespace. http://www.ietf.org/rfc/rfc4122.txt, 2005.

[51] A. Modarressi, A. Imani, M. Fayyaz, H. Schütze, Ret-LLM: towards a general readwrite memory for large language models, arXiv preprint (2023), https://doi.org/10.48550/arXiv.2305.14322 arXiv:2305.14322.

[52] F. Shi, X. Chen, K. Misra, N. Scales, D. Dohan, E.H. Chi, N. Sch¨ arli, D. Zhou, Large language models can be easily distracted by irrelevant context, in: International Conference on Machine Learning, PMLR, 2023, pp. 31210–31227, https://doi.org/10.48550/arXiv.2302.00093.

[53] S. Bradshaw, E. Brazil, K. Chodorow, MongoDB: The Definitive Guide: Powerful and Scalable Data Storage, O’Reilly Media, Inc, 2019. ISBN: 1491954418.

[54] B. Momjian, PostgreSQL: Introduction and Concepts, Addison-Wesley, New York, 2001 (ISBN: 9780201703313).

[55] S. Sivasubramanian, Amazon dynamoDB: A seamlessly scalable non-relational database service, in: Proceedings of the 2012 ACM SIGMOD International Conference on Management of Data, 2012, pp. 729–730, https://doi.org/10.1145/2213836.2213945.

[56] E.J. Williams, Experimental designs balanced for the estimation of residual effects of treatments, Aust. J. Chem. 2 (2) (1949) 149–168, https://doi.org/10.1071/CH9490149.

[57] X. Xie, Y. Wang, Y. Cui, S. Yu, D. Chen, J. Chu, Evaluation of cognitive load and user experience in alternative interaction modes under different noise degrees, Adv. Eng. Inform. 65 (2025) 103328, https://doi.org/10.1016/j.aei.2025.103328.

[58] S.G. Hart, L.E. Staveland, Development of NASA-TLX (task load index): results of empirical and theoretical research, Adv. Psychol. Res. 52 (1988) 139–183, https:// doi.org/10.1016/S0166-4115(08)62386-9.

[59] J. Brooke, SUS: a quick and dirty usability scale, Usabil. Eval. Indus. 189 (194) (1996) 4–7, https://doi.org/10.1201/9781498710411-35.

[60] M. K¨ orber, Theoretical considerations and development of a questionnaire to measure trust in automation, in: Congress of the International Ergonomics Association, Springer, 2018, pp. 13–30, https://doi.org/10.1007/978-3-319-96074-6_2.

[61] M. Hassenzahl, User experience (UX) towards an experiential perspective on product quality, in: IHM '08: Proceedings of the 20th Conference on l'Interaction Homme-Machine, 2008, pp. 11–15, https://doi.org/10.1145/1512714.1512717.

[62] Y. Lei, Y. Wang, T. Caslin, A. Wisowaty, X. Zhu, M. Khamis, J. Ye, Dynamicread: exploring robust gaze interaction methods for reading on handheld mobile devices under dynamic conditions, Proc. ACM Hum. Comput. Interact. 7 (ETRA) (2023) 1–17, https://doi.org/10.1145/3591127.

[63] M.X. Liu, T. Wu, T. Chen, F.M. Li, A. Kittur, B.A. Myers, Selenite: Scaffolding online sensemaking with comprehensive overviews elicited from large language models, in: Proceedings of the 2024 CHI Conference on Human Factors in Computing Systems, 2024, pp. 1–26, https://doi.org/10.1145/3613904.3642149.

[64] S.W. Greenhouse, S. Geisser, On methods in the analysis of profile data, Psychometrika 24 (2) (1959) 95–112, https://doi.org/10.1007/BF02289823.

[65] Z. Yuan, H. Yuan, C. Tan, W. Wang, S. Huang, How well do large language models perform in arithmetic tasks? arXiv preprint (2023) https://doi.org/10.48550/arXiv.2304.02015 arXiv:2304.02015.

[66] G.V. Glass, P.D. Peckham, J.R. Sanders, Consequences of failure to meet assumptions underlying the fixed effects analyses of variance and covariance, Rev. Educ. Res. 42 (3) (1972) 237–288, https://doi.org/10.3102/00346543042003237.

[67] S. Afroogh, A. Akbari, E. Malone, M. Kargar, H. Alambeigi, Trust in AI: progress, challenges, and future directions, Human. Soc. Sci. Commun. 11 (1) (2024) 1–30, https://doi.org/10.1057/s41599-024-04044-8.

[68] T.A. Bach, A. Khan, H. Hallock, G. Beltr˜ao, S. Sousa, A systematic literature review of user trust in AI-enabled systems: an HCI perspective, Int. J. Hum.-Comput. Interact. 40 (5) (2024) 1251–1266, https://doi.org/10.1080/10447318.2022.2138826.

[69] Y. Liu, G. Deng, Y. Li, K. Wang, Z. Wang, X. Wang, T. Zhang, Y. Liu, H. Wang, Y. Zheng, Prompt injection attack against llm-integrated applications, arXiv preprint (2023), https://doi.org/10.48550/arXiv.2306.05499 arXiv:2306.05499.
