workspace "Office assistant" "A pilot for a small law office. The office runs it after we leave." {

    configuration {
        scope softwaresystem
    }

    model {
        staff = person "Office staff" "Ask general questions and get case notes summarised."

        assistant = softwareSystem "Office assistant" "Answers questions and summarises notes." {
            !docs docs
            !adrs decisions

            gateway = container "Gateway" "Decides which model may see what." "LiteLLM" {
                properties {
                    "owner" "Mara, office manager"
                }
            }
            office = container "Office model" "A small model on a computer in the office." "llama.cpp" {
                properties {
                    "owner" "Jon, IT support"
                }
            }
        }

        cloud = softwareSystem "Cloud model" "Any provider with the same interface. We rent it." "Outside" {
            properties {
                "owner" "Mara, office manager"
            }
        }

        staff -> gateway "Ask" "HTTPS"

        # "allows" says what may take this path. The lab compares it with what really happens.
        gateway -> cloud "Sends general questions" "HTTPS" "Model call" {
            properties {
                "allows" "general"
            }
        }
        gateway -> office "Sends case notes, and general questions when the cloud is down" "HTTP" "Model call" {
            properties {
                "allows" "general, case-notes"
            }
        }
    }

    views {
        systemContext assistant "who-uses-it" "Who uses it, and what is outside the office." {
            include *
            autoLayout lr
        }
        container assistant "where-text-goes" "Where questions and case notes go." {
            include *
            autoLayout lr
        }
        styles {
            element "Element" {
                background #1f5f8b
                color #ffffff
            }
            element "Person" {
                shape person
            }
            element "Outside" {
                background #8a5a00
            }
        }
    }
}
