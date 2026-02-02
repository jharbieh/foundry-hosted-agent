import asyncio
import os
import sys
from contextlib import asynccontextmanager

from agent_framework import WorkflowBuilder
from agent_framework.azure import AzureAIAgentClient
from agent_framework.observability import configure_otel_providers
from azure.identity.aio import DefaultAzureCredential, ManagedIdentityCredential
from dotenv import load_dotenv

load_dotenv(override=True)

# Configuration for retry logic and rate limiting handling
MAX_RETRIES = 3
INITIAL_RETRY_DELAY = 1  # seconds
BACKOFF_MULTIPLIER = 2


def get_credential():
    """Will use Managed Identity when running in Azure, otherwise falls back to DefaultAzureCredential."""
    return (
        ManagedIdentityCredential()
        if os.getenv("MSI_ENDPOINT")
        else DefaultAzureCredential()
    )


@asynccontextmanager
async def create_agents():
    async with (
        get_credential() as credential,
        AzureAIAgentClient(credential=credential) as writer_client,
        AzureAIAgentClient(credential=credential) as reviewer_client,
    ):
        writer = writer_client.create_agent(
            name="Writer",
            instructions="You are an excellent content writer. You create new content and edit contents based on the feedback.",
        )
        reviewer = reviewer_client.create_agent(
            name="Reviewer",
            instructions="You are an excellent content reviewer. Provide actionable feedback to the writer about the provided content in the most concise manner possible.",
        )
        yield writer, reviewer


def create_workflow(writer, reviewer):
    workflow = (
        WorkflowBuilder(name="Writer-Reviewer")
        .register_agent(lambda: writer, name="Writer", output_response=True)
        .register_agent(lambda: reviewer, name="Reviewer", output_response=True)
        .set_start_executor("Writer")
        .add_edge("Writer", "Reviewer")
        .build()
    )
    return workflow.as_agent()


async def main() -> None:
    """
    The writer and reviewer multi-agent workflow.

    Usage:
        python agent.py          # Run in server mode (default)
        python agent.py --cli    # Run in CLI mode for testing

    Environment variables required:
    - AZURE_AI_PROJECT_ENDPOINT: Your Microsoft Foundry project endpoint
    - AZURE_AI_MODEL_DEPLOYMENT_NAME: Your Microsoft Foundry model deployment name
    """
    # Initialize observability for visualization in local.
    if not os.getenv("MSI_ENDPOINT"):
        configure_otel_providers(
            vs_code_extension_port=4319, enable_sensitive_data=False
        )

    async with create_agents() as (writer, reviewer):
        agent = create_workflow(writer, reviewer)

        # Check if running in CLI mode (default is server mode)
        if "--cli" in sys.argv:
            # CLI mode for testing
            print("Running workflow agent in CLI mode...")

            # Test with a sample query
            user_message = "Create a slogan for a new electric SUV that is affordable and fun to drive."
            print(f"\nUser: {user_message}\n")

            response = await agent.run(user_message)
            for msg in response.messages:
                if msg.text:
                    print(msg.author_name + ": " + msg.text + "\n")
        else:
            # Server mode (default)
            print("Starting workflow agent HTTP server...")
            from azure.ai.agentserver.agentframework import from_agent_framework

            await from_agent_framework(agent).run_async()


if __name__ == "__main__":
    asyncio.run(main())
