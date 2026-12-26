workspace "Shop assistant" "The architecture chosen in adr-001.md. [Rn] marks the requirement each part serves." {

    model {
        customer = person "Customer" "Asks about returns, delivery and orders"
        agentDesk = person "Service desk" "Answers what the assistant hands over"

        assistant = softwareSystem "Shop assistant" {
            api = container "Answer API" "One versioned contract with documented errors [R8]" "OpenAPI"
            search = container "Policy search" "Finds the passages an answer must cite [R1, R2]" "Search index"
            answerer = container "Answer step" "Answers from the passages or declines [R1, R3]" "Model call"
            handover = container "Handover queue" "Passes order questions to a person and changes nothing itself [R7]" "Queue"
            log = container "Request log" "Request id, model version, tokens and time for every reply [R4, R5, R6]" "Table"
        }

        customer -> api "Asks a question"
        api -> search "Looks up"
        search -> answerer "Passages"
        api -> handover "What it declines"
        handover -> agentDesk "Assigns"
        answerer -> log "Records"
    }

    views {
        systemContext assistant "Context" {
            include *
            autoLayout lr
        }
        container assistant "Containers" {
            include *
            autoLayout lr
        }
    }
}
