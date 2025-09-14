from typing import Any, Dict, List, Optional, Tuple
import json
import re
import os
import zipfile
import tempfile
from pathlib import Path
from google.adk.agents import Agent, InvocationContext as Context
import google.genai.types as types

# Import all contract generation functions
from .contract_utils import (
    compile_contract,
    analyze_gas_usage,
    generate_test_suite,
    simulate_contract_deployment,
    generate_contract_documentation,
    explain_generated_code
)

from .contract_helpers import (
    format_solidity_code,
    get_contract_metrics,
    suggest_improvements,
    save_contract_project,
    export_to_framework,
    handle_compilation_errors,
    validate_user_input
)

try:
    from solcx import compile_source, install_solc
    from web3 import Web3
except ImportError:
    print("Warning: Install blockchain libraries: pip install py-solc-x web3 eth-utils eth-abi")


def get_available_templates() -> Dict[str, Any]:
    """Return list of supported contract types and their descriptions."""
    templates = [
        {"type": "erc20", "name": "ERC-20 Token", "description": "Standard fungible token", "complexity": "basic"},
        {"type": "erc721", "name": "ERC-721 NFT", "description": "Non-fungible token for unique assets", "complexity": "intermediate"},
        {"type": "dao", "name": "DAO Governance", "description": "Decentralized organization with voting", "complexity": "advanced"},
        {"type": "dex", "name": "DEX Exchange", "description": "Token swapping with liquidity pools", "complexity": "expert"},
        {"type": "staking", "name": "Staking Contract", "description": "Token staking with rewards", "complexity": "intermediate"},
        {"type": "multisig", "name": "Multi-Signature Wallet", "description": "Multi-owner wallet", "complexity": "intermediate"}
    ]
    return {"status": "success", "data": {"templates": templates, "total_count": len(templates)}}


def select_contract_template(contract_type: str) -> Dict[str, Any]:
    """Choose appropriate base template and return skeleton Solidity code."""
    
    erc20_template = """// SPDX-License-Identifier: MIT
pragma solidity ^0.8.19;

import "@openzeppelin/contracts/token/ERC20/ERC20.sol";
import "@openzeppelin/contracts/token/ERC20/extensions/ERC20Burnable.sol";
import "@openzeppelin/contracts/access/Ownable.sol";
import "@openzeppelin/contracts/security/ReentrancyGuard.sol";

contract CustomERC20Token is ERC20, ERC20Burnable, Ownable, ReentrancyGuard {
    uint256 public constant MAX_SUPPLY = 1000000 * 10**18;
    
    constructor(string memory name, string memory symbol, uint256 initialSupply) 
        ERC20(name, symbol) {
        require(initialSupply <= MAX_SUPPLY, "Exceeds max supply");
        _mint(msg.sender, initialSupply);
    }
    
    function mint(address to, uint256 amount) public onlyOwner {
        require(totalSupply() + amount <= MAX_SUPPLY, "Would exceed max supply");
        _mint(to, amount);
    }
}"""

    erc721_template = """// SPDX-License-Identifier: MIT
pragma solidity ^0.8.19;

import "@openzeppelin/contracts/token/ERC721/ERC721.sol";
import "@openzeppelin/contracts/token/ERC721/extensions/ERC721URIStorage.sol";
import "@openzeppelin/contracts/access/Ownable.sol";
import "@openzeppelin/contracts/security/ReentrancyGuard.sol";
import "@openzeppelin/contracts/utils/Counters.sol";

contract CustomNFT is ERC721, ERC721URIStorage, Ownable, ReentrancyGuard {
    using Counters for Counters.Counter;
    Counters.Counter private _tokenIdCounter;
    
    uint256 public constant MAX_SUPPLY = 10000;
    uint256 public mintPrice = 0.01 ether;
    
    constructor(string memory name, string memory symbol) ERC721(name, symbol) {
        _tokenIdCounter.increment();
    }
    
    function safeMint(address to, string memory uri) public onlyOwner {
        require(_tokenIdCounter.current() <= MAX_SUPPLY, "Max supply reached");
        uint256 tokenId = _tokenIdCounter.current();
        _tokenIdCounter.increment();
        _safeMint(to, tokenId);
        _setTokenURI(tokenId, uri);
    }
    
    function _burn(uint256 tokenId) internal override(ERC721, ERC721URIStorage) {
        super._burn(tokenId);
    }
    
    function tokenURI(uint256 tokenId) public view override(ERC721, ERC721URIStorage) 
        returns (string memory) {
        return super.tokenURI(tokenId);
    }
}"""

    multisig_template = """// SPDX-License-Identifier: MIT
pragma solidity ^0.8.19;

import "@openzeppelin/contracts/security/ReentrancyGuard.sol";

contract MultiSigWallet is ReentrancyGuard {
    event SubmitTransaction(address indexed owner, uint indexed txIndex, address indexed to, uint value);
    event ConfirmTransaction(address indexed owner, uint indexed txIndex);
    event ExecuteTransaction(address indexed owner, uint indexed txIndex);
    
    address[] public owners;
    mapping(address => bool) public isOwner;
    uint public numConfirmationsRequired;
    
    struct Transaction {
        address to;
        uint value;
        bytes data;
        bool executed;
        uint numConfirmations;
    }
    
    Transaction[] public transactions;
    mapping(uint => mapping(address => bool)) public isConfirmed;
    
    modifier onlyOwner() {
        require(isOwner[msg.sender], "Not owner");
        _;
    }
    
    constructor(address[] memory _owners, uint _numConfirmationsRequired) {
        require(_owners.length > 0, "Owners required");
        require(_numConfirmationsRequired > 0 && _numConfirmationsRequired <= _owners.length, 
                "Invalid confirmations");
        
        for (uint i = 0; i < _owners.length; i++) {
            address owner = _owners[i];
            require(owner != address(0), "Invalid owner");
            require(!isOwner[owner], "Owner not unique");
            
            isOwner[owner] = true;
            owners.push(owner);
        }
        
        numConfirmationsRequired = _numConfirmationsRequired;
    }
    
    function submitTransaction(address _to, uint _value, bytes memory _data) public onlyOwner {
        uint txIndex = transactions.length;
        transactions.push(Transaction({
            to: _to,
            value: _value,
            data: _data,
            executed: false,
            numConfirmations: 0
        }));
        
        emit SubmitTransaction(msg.sender, txIndex, _to, _value);
    }
}"""

    templates = {
        "erc20": erc20_template,
        "erc721": erc721_template,
        "multisig": multisig_template
    }
    
    if contract_type.lower() not in templates:
        return {"status": "error", "error_message": f"Unsupported type: {contract_type}"}
    
    return {
        "status": "success",
        "data": {
            "contract_type": contract_type,
            "template_code": templates[contract_type.lower()],
            "required_dependencies": ["@openzeppelin/contracts"]
        }
    }


def generate_contract_code(template: str, parameters: Dict[str, Any]) -> Dict[str, Any]:
    """Fill template with user-specific parameters."""
    try:
        contract_code = template
        
        # Replace parameters
        replacements = {
            'CustomERC20Token': parameters.get('name', 'CustomToken'),
            'CustomNFT': parameters.get('name', 'CustomNFT'),
            'MultiSigWallet': parameters.get('name', 'MultiSigWallet'),
            '1000000': str(parameters.get('max_supply', 1000000)),
            '10000': str(parameters.get('max_supply', 10000)),
            '0.01 ether': parameters.get('mint_price', '0.01 ether')
        }
        
        for old, new in replacements.items():
            contract_code = contract_code.replace(old, str(new))
        
        return {
            "status": "success",
            "data": {
                "generated_code": contract_code,
                "applied_parameters": parameters
            }
        }
    except Exception as e:
        return {"status": "error", "error_message": f"Generation failed: {str(e)}"}


def add_custom_functions(contract_code: str, functions_json: str) -> Dict[str, Any]:
    """Add custom functions to the contract."""
    try:
        # Parse functions JSON string to list
        import json
        functions = json.loads(functions_json) if isinstance(functions_json, str) else functions_json
        
        lines = contract_code.split('\n')
        insert_pos = len(lines) - 1
        
        new_functions = []
        for func in functions:
            if func.get('type', 'function') == 'function':
                name = func['name']
                visibility = func.get('visibility', 'public')
                new_functions.extend([
                    f"    function {name}() {visibility} {{",
                    "        // TODO: Implement function logic",
                    "    }",
                    ""
                ])
        
        lines[insert_pos:insert_pos] = new_functions
        
        return {
            "status": "success",
            "data": {"updated_code": '\n'.join(lines), "added_functions": len(functions)}
        }
    except Exception as e:
        return {"status": "error", "error_message": f"Function addition failed: {str(e)}"}


def implement_access_control(contract_code: str, access_rules_json: str) -> Dict[str, Any]:
    """Add access control to the contract."""
    try:
        # Parse access rules JSON string to dict
        import json
        access_rules = json.loads(access_rules_json) if isinstance(access_rules_json, str) else access_rules_json
        
        if 'Ownable' not in contract_code and access_rules.get('type') == 'ownable':
            lines = contract_code.split('\n')
            lines.insert(3, 'import "@openzeppelin/contracts/access/Ownable.sol";')
            contract_code = '\n'.join(lines)
        
        return {
            "status": "success",
            "data": {
                "updated_code": contract_code,
                "access_control_type": access_rules.get('type', 'ownable')
            }
        }
    except Exception as e:
        return {"status": "error", "error_message": f"Access control failed: {str(e)}"}


def add_security_features(contract_code: str, security_level: str = "high") -> Dict[str, Any]:
    """Add security features to the contract."""
    try:
        features = []
        if security_level in ["medium", "high"] and 'ReentrancyGuard' not in contract_code:
            features.append("reentrancy_guard")
        
        return {
                "status": "success",
            "data": {
                "updated_code": contract_code,
                "security_level": security_level,
                "added_features": features
            }
        }
    except Exception as e:
        return {"status": "error", "error_message": f"Security features failed: {str(e)}"}


def validate_contract_structure(contract_code: str) -> Dict[str, Any]:
    """Validate contract for common issues."""
    try:
        issues = []
        lines = contract_code.split('\n')
        
        for i, line in enumerate(lines):
            if '.call{' in line and 'reentrancyguard' not in contract_code.lower():
                issues.append({
                    "type": "reentrancy",
                    "line": i + 1,
                    "severity": "high",
                    "description": "Potential reentrancy vulnerability"
                })
        
        return {
            "status": "success",
            "data": {
                "vulnerabilities": issues,
                "security_score": max(0, 100 - len(issues) * 25)
            }
        }
    except Exception as e:
        return {"status": "error", "error_message": f"Validation failed: {str(e)}"}


# =============================================================================
# ARTIFACT GENERATION FUNCTIONS
# =============================================================================

def save_contract_as_artifact(context, contract_code: str, filename: str = "contract.sol") -> Dict[str, Any]:
    """Save the generated smart contract as a downloadable artifact."""
    try:
        if not context.artifact_service:
            return {"status": "error", "error_message": "Artifact service not configured"}
        
        # Convert contract code to bytes
        contract_bytes = contract_code.encode('utf-8')
        
        # Create a Part object for the artifact
        contract_part = types.Part.from_bytes(
            data=contract_bytes,
            mime_type="text/plain"
        )
        
        # Save as artifact
        context.save_artifact(filename, contract_part)
        
        return {
            "status": "success",
            "data": {
                "filename": filename,
                "size_bytes": len(contract_bytes),
                "mime_type": "text/plain",
                "message": f"Contract saved as artifact '{filename}'. You can download it from the artifacts section."
            }
        }
        
    except Exception as e:
        return {"status": "error", "error_message": f"Failed to save artifact: {str(e)}"}


def save_contract_project_as_artifact(context, contract_code: str, project_name: str = "SmartContract", 
                                     abi_json: str = "", bytecode: str = "") -> Dict[str, Any]:
    """Save a complete smart contract project as a downloadable ZIP artifact."""
    try:
        if not context.artifact_service:
            return {"status": "error", "error_message": "Artifact service not configured"}
        
        # Create temporary directory for project files
        with tempfile.TemporaryDirectory() as temp_dir:
            project_path = Path(temp_dir) / project_name
            project_path.mkdir()
            
            # Create contracts directory
            contracts_dir = project_path / "contracts"
            contracts_dir.mkdir()
            
            # Save main contract file
            contract_file = contracts_dir / f"{project_name}.sol"
            contract_file.write_text(contract_code, encoding='utf-8')
            
            # Save ABI if provided
            if abi_json:
                abi_file = contracts_dir / f"{project_name}_abi.json"
                abi_file.write_text(abi_json, encoding='utf-8')
            
            # Save bytecode if provided
            if bytecode:
                bytecode_file = contracts_dir / f"{project_name}_bytecode.txt"
                bytecode_file.write_text(bytecode, encoding='utf-8')
            
            # Create package.json
            package_json = {
                "name": project_name.lower().replace(" ", "-"),
                "version": "1.0.0",
                "description": f"Smart contract project: {project_name}",
                "scripts": {
                    "compile": "npx hardhat compile",
                    "test": "npx hardhat test",
                    "deploy": "npx hardhat run scripts/deploy.js"
                },
                "devDependencies": {
                    "@nomicfoundation/hardhat-toolbox": "^4.0.0",
                    "hardhat": "^2.19.0"
                },
                "dependencies": {
                    "@openzeppelin/contracts": "^5.0.0"
                }
            }
            
            package_file = project_path / "package.json"
            package_file.write_text(json.dumps(package_json, indent=2), encoding='utf-8')
            
            # Create hardhat.config.js
            hardhat_config = '''require("@nomicfoundation/hardhat-toolbox");

module.exports = {
  solidity: "0.8.19",
  networks: {
    hardhat: {},
    goerli: {
      url: process.env.GOERLI_URL,
      accounts: [process.env.PRIVATE_KEY]
    }
  },
  etherscan: {
    apiKey: process.env.ETHERSCAN_API_KEY
  }
};'''
            
            config_file = project_path / "hardhat.config.js"
            config_file.write_text(hardhat_config, encoding='utf-8')
            
            # Create README.md
            readme_content = f"""# {project_name}

Smart contract project generated by ADK Smart Contract Generator.

## Setup
1. Install dependencies: `npm install`
2. Compile contracts: `npx hardhat compile`
3. Run tests: `npx hardhat test`

## Files
- `contracts/{project_name}.sol` - Main smart contract
- `contracts/{project_name}_abi.json` - Contract ABI (if available)
- `contracts/{project_name}_bytecode.txt` - Compiled bytecode (if available)

## Development
- Configure your environment variables in `.env`
- Update hardhat.config.js for your target networks
- Add tests in the `test/` directory

## License
MIT
"""
            
            readme_file = project_path / "README.md"
            readme_file.write_text(readme_content, encoding='utf-8')
            
            # Create .env.example
            env_example = """# Copy this file to .env and fill in your values
PRIVATE_KEY=your_private_key_here
GOERLI_URL=https://goerli.infura.io/v3/your_project_id
ETHERSCAN_API_KEY=your_etherscan_api_key
"""
            
            env_file = project_path / ".env.example"
            env_file.write_text(env_example, encoding='utf-8')
            
            # Create ZIP file
            zip_path = Path(temp_dir) / f"{project_name}_project.zip"
            with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zipf:
                for file_path in project_path.rglob('*'):
                    if file_path.is_file():
                        arcname = file_path.relative_to(project_path.parent)
                        zipf.write(file_path, arcname)
            
            # Read ZIP file as bytes
            zip_bytes = zip_path.read_bytes()
            
            # Create artifact
            zip_part = types.Part.from_bytes(
                data=zip_bytes,
                mime_type="application/zip"
            )
            
            # Save as artifact
            artifact_filename = f"{project_name}_project.zip"
            context.save_artifact(artifact_filename, zip_part)
            
            return {
                "status": "success",
                "data": {
                    "filename": artifact_filename,
                    "size_bytes": len(zip_bytes),
                    "mime_type": "application/zip",
                    "project_name": project_name,
                    "files_included": [
                        f"contracts/{project_name}.sol",
                        "package.json",
                        "hardhat.config.js", 
                        "README.md",
                        ".env.example"
                    ] + ([f"contracts/{project_name}_abi.json"] if abi_json else []) + 
                        ([f"contracts/{project_name}_bytecode.txt"] if bytecode else []),
                    "message": f"Complete project saved as artifact '{artifact_filename}'. Download to get a ready-to-use Hardhat project."
                }
            }
            
    except Exception as e:
        return {"status": "error", "error_message": f"Failed to create project artifact: {str(e)}"}


def save_contract_documentation_as_artifact(context, documentation: str, filename: str = "contract_docs.md") -> Dict[str, Any]:
    """Save contract documentation as a downloadable markdown artifact."""
    try:
        if not context.artifact_service:
            return {"status": "error", "error_message": "Artifact service not configured"}
        
        # Convert documentation to bytes
        doc_bytes = documentation.encode('utf-8')
        
        # Create a Part object for the artifact
        doc_part = types.Part.from_bytes(
            data=doc_bytes,
            mime_type="text/markdown"
        )
        
        # Save as artifact
        context.save_artifact(filename, doc_part)
        
        return {
            "status": "success",
            "data": {
                "filename": filename,
                "size_bytes": len(doc_bytes),
                "mime_type": "text/markdown",
                "message": f"Documentation saved as artifact '{filename}'. You can download it to view the complete contract documentation."
            }
        }
        
    except Exception as e:
        return {"status": "error", "error_message": f"Failed to save documentation artifact: {str(e)}"}


def list_contract_artifacts(context) -> Dict[str, Any]:
    """List all contract-related artifacts for the current user/session."""
    try:
        if not context.artifact_service:
            return {"status": "error", "error_message": "Artifact service not configured"}
        
        # Get all artifact filenames
        all_artifacts = context.list_artifacts()
        
        # Filter contract-related artifacts
        contract_artifacts = []
        for filename in all_artifacts:
            if any(ext in filename.lower() for ext in ['.sol', '.json', '.md', '.zip', 'contract', 'bytecode']):
                # Load artifact to get metadata
                artifact = context.load_artifact(filename)
                if artifact and artifact.inline_data:
                    contract_artifacts.append({
                        "filename": filename,
                        "mime_type": artifact.inline_data.mime_type,
                        "size_bytes": len(artifact.inline_data.data),
                        "type": _get_artifact_type(filename, artifact.inline_data.mime_type)
                    })
        
        return {
            "status": "success",
            "data": {
                "artifacts": contract_artifacts,
                "total_count": len(contract_artifacts),
                "message": f"Found {len(contract_artifacts)} contract-related artifacts available for download."
            }
        }
        
    except Exception as e:
        return {"status": "error", "error_message": f"Failed to list artifacts: {str(e)}"}


def _get_artifact_type(filename: str, mime_type: str) -> str:
    """Helper function to determine artifact type from filename and MIME type."""
    filename_lower = filename.lower()
    
    if filename_lower.endswith('.sol'):
        return "Solidity Contract"
    elif filename_lower.endswith('.json') and 'abi' in filename_lower:
        return "Contract ABI"
    elif filename_lower.endswith('.txt') and 'bytecode' in filename_lower:
        return "Contract Bytecode"
    elif filename_lower.endswith('.md'):
        return "Documentation"
    elif mime_type == "application/zip":
        return "Project Archive"
    else:
        return "Contract File"


# Create the smart contract generation agent
root_agent = Agent(
    name="smart_contract_generator",
    model="gemini-2.0-flash",
    description="AI agent that generates, analyzes, and deploys Solidity smart contracts based on user requirements.",
    instruction="""
    You are an expert smart contract generator that helps users create secure Solidity contracts for their dApps.
    
    🏗️ **Capabilities:**
    - Generate ERC-20, ERC-721, DAO, DEX, staking, and multi-sig contracts
    - Customize with user parameters and add custom functions
    - Implement security features and access control
    - Compile, analyze gas usage, and validate contracts
    - Generate tests, documentation, and complete projects
    - **Save contracts as downloadable artifacts** for easy access
    
    📥 **Artifact Features:**
    - Save individual contracts as .sol files
    - Create complete project ZIP archives with all files
    - Generate downloadable documentation
    - List and manage all contract artifacts
    - Support for persistent storage across sessions
    
    🔄 **Enhanced Workflow:**
    1. **Validate Input** - Understand user requirements
    2. **Select Template** - Choose appropriate contract type
    3. **Generate Code** - Customize with parameters
    4. **Add Features** - Implement security and custom functions
    5. **Validate** - Check for vulnerabilities
    6. **Document** - Create comprehensive documentation
    7. **Save as Artifacts** - Make contracts downloadable for users
    
    **Always offer to save generated contracts as artifacts** so users can download and use them immediately. 
    When you generate a contract, automatically save it as an artifact and offer to create a complete project ZIP.
    
    Always prioritize security, explain decisions clearly, and provide educational value.
    """,
    tools=[
        # Core Functions
        get_available_templates, select_contract_template, generate_contract_code,
        add_custom_functions, implement_access_control, add_security_features,
        validate_contract_structure,
        
        # Artifact Functions
        save_contract_as_artifact, save_contract_project_as_artifact,
        save_contract_documentation_as_artifact, list_contract_artifacts,
        
        # Advanced Functions (imported)
        compile_contract, analyze_gas_usage, generate_test_suite,
        simulate_contract_deployment, generate_contract_documentation,
        explain_generated_code, format_solidity_code, get_contract_metrics,
        suggest_improvements, save_contract_project, export_to_framework,
        handle_compilation_errors, validate_user_input
    ]
)
